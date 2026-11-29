const unfold = (text, quotedPrintable = false) => {
  let normalized = text.replace(/\r\n?/g, '\n');
  if (quotedPrintable) normalized = normalized.replace(/=\n/g, '');
  const lines = [];
  for (const line of normalized.split('\n')) {
    if (/^[ \t]/.test(line) && lines.length) lines[lines.length - 1] += line.slice(1);
    else if (line) lines.push(line);
  }
  return lines;
};

const property = (line) => {
  const separator = line.indexOf(':');
  if (separator < 0) throw new Error('An interchange property is missing its colon separator.');
  const [head, ...parameters] = line.slice(0, separator).split(';');
  const params = {};
  for (const parameter of parameters) {
    const equal = parameter.indexOf('=');
    if (equal >= 0) params[parameter.slice(0, equal).toUpperCase()] = parameter.slice(equal + 1).replace(/^"|"$/g, '');
  }
  let value = line.slice(separator + 1);
  if ((params.ENCODING || '').toLowerCase() === 'quoted-printable') {
    const bytes = [];
    for (let i = 0; i < value.length;) {
      if (value[i] === '=' && /^[0-9a-f]{2}$/i.test(value.slice(i + 1, i + 3))) {
        bytes.push(parseInt(value.slice(i + 1, i + 3), 16)); i += 3;
      } else {
        bytes.push(...new TextEncoder().encode(value[i])); i++;
      }
    }
    try { value = new TextDecoder(params.CHARSET || 'utf-8', {fatal:true}).decode(new Uint8Array(bytes)); }
    catch { throw new Error(`Unsupported or invalid ${params.CHARSET || 'UTF-8'} text encoding.`); }
  }
  return {name:head.split('.').at(-1).toUpperCase(), params, value};
};

const unescapeValue = value => value.replace(/\\([\\,;nN])/g, (_, char) => char.toLowerCase() === 'n' ? '\n' : char);
const splitEscaped = (value, delimiter) => {
  const parts=[];let current='';let escaped=false;
  for(const char of value){if(char===delimiter&&!escaped){parts.push(current);current='';}else current+=char;if(char==='\\'&&!escaped)escaped=true;else escaped=false;}
  parts.push(current);return parts;
};

/** @param {string} text */
export function parseVcf(text) {
  text=text.replace(/^\uFEFF/,'');
  const cards=[];let current=null;
  for(const line of unfold(text,true)){
    const marker=line.toUpperCase();
    if(marker==='BEGIN:VCARD'){if(current)throw new Error('A contact started before the previous contact ended.');current=[];}
    else if(marker==='END:VCARD'){if(!current)throw new Error('Found END:VCARD without BEGIN:VCARD.');cards.push(current);current=null;}
    else if(current)current.push(line);
    else throw new Error('Unexpected content outside a vCard contact.');
  }
  if(current)throw new Error('The final contact is missing END:VCARD.');
  if(!cards.length)throw new Error('No vCard contacts were found.');
  const seen=new Set(),duplicates=[];
  const contacts=cards.map((card,index)=>{
    const values={};
    for(const line of card){const item=property(line);(values[item.name]??=[]).push(item);}
    const version=values.VERSION?.[0]?.value;
    if(!['2.1','3.0','4.0'].includes(version))throw new Error(`Contact ${index+1} has an unsupported or missing vCard version.`);
    if(!values.FN&&!values.N)throw new Error(`Contact ${index+1} is missing FN or N.`);
    let name=unescapeValue(values.FN?.[0]?.value||'').trim();
    if(!name&&values.N){const parts=splitEscaped(values.N[0].value,';').map(unescapeValue);name=[parts[1],parts[0]].filter(Boolean).join(' ').trim();}
    const phones=(values.TEL||[]).map(x=>unescapeValue(x.value));
    const emails=(values.EMAIL||[]).map(x=>unescapeValue(x.value));
    const addresses=(values.ADR||[]).map(x=>{const p=splitEscaped(x.value,';').map(unescapeValue);while(p.length<7)p.push('');return {po_box:p[0],extended:p[1],street:p[2],locality:p[3],region:p[4],postal_code:p[5],country:p[6]};});
    const organization=(values.ORG||[]).map(x=>splitEscaped(x.value,';').map(unescapeValue).filter(Boolean).join(' '));
    const fingerprint=JSON.stringify([name.toLowerCase(),phones.map(x=>x.toLowerCase()).sort(),emails.map(x=>x.toLowerCase()).sort()]);
    if(seen.has(fingerprint))duplicates.push(index+1);seen.add(fingerprint);
    return {name,phones,emails,addresses,organization,notes:(values.NOTE||[]).map(x=>unescapeValue(x.value)),birthdays:(values.BDAY||[]).map(x=>unescapeValue(x.value)),photo_present:(values.PHOTO||[]).some(x=>Boolean(x.value))};
  });
  return {count:contacts.length,contacts,duplicate_indexes:duplicates};
}

/** @param {string} text */
export function parseIcs(text) {
  text=text.replace(/^\uFEFF/,'');
  const lines=unfold(text);if(lines.filter(x=>x.toUpperCase()==='BEGIN:VCALENDAR').length!==1||lines.filter(x=>x.toUpperCase()==='END:VCALENDAR').length!==1)throw new Error('An iCalendar file must contain one BEGIN:VCALENDAR and one END:VCALENDAR.');
  const stack=[];const root={};
  for(const line of lines){const upper=line.toUpperCase();if(upper.startsWith('BEGIN:')){const component=upper.slice(6);if(component==='VCALENDAR'&&stack.length)throw new Error('VCALENDAR cannot be nested.');if(component!=='VCALENDAR'&&!stack.length)throw new Error('Found a component outside VCALENDAR.');stack.push(component);}else if(upper.startsWith('END:')){const component=upper.slice(4);if(stack.at(-1)!==component)throw new Error(`Mismatched END:${component} component.`);stack.pop();}else{if(!stack.length)throw new Error('Found content outside VCALENDAR.');if(stack.length===1){const p=property(line);root[p.name]??=p.value;}}}
  if(stack.length)throw new Error(`Unclosed ${stack.at(-1)} component.`);if(root.VERSION!=='2.0')throw new Error('iCalendar VERSION:2.0 is required.');
  const eventLines=[];let current=null;let depth=0;
  for(const line of lines){const upper=line.toUpperCase();if(upper==='BEGIN:VEVENT'){if(current)throw new Error('An event started before the previous event ended.');current=[];depth=1;}else if(current){current.push(line);if(upper.startsWith('BEGIN:'))depth++;if(upper.startsWith('END:'))depth--;if(depth===0){eventLines.push(current);current=null;}}else if(upper==='END:VEVENT')throw new Error('Found END:VEVENT without BEGIN:VEVENT.');}
  if(current)throw new Error('The final event is missing END:VEVENT.');if(!eventLines.length)throw new Error('No calendar events were found.');
  const seenUids=new Set(),seenContent=new Set(),duplicates=[];
  const events=eventLines.map((event,index)=>{
    const values={};for(const line of event){const p=property(line);(values[p.name]??=[]).push(p);}
    if(!values.DTSTART)throw new Error(`Event ${index+1} is missing DTSTART.`);
    const start=values.DTSTART[0].value;if(!/^\d{8}(?:T\d{4}(?:\d{2}(?:\.\d+)?)?Z?)?$/.test(start))throw new Error(`Event ${index+1} has an invalid DTSTART.`);
    const uid=values.UID?.[0]?.value||'';if(!uid)throw new Error(`Event ${index+1} is missing UID.`);if(!values.DTSTAMP)throw new Error(`Event ${index+1} is missing DTSTAMP.`);
    const summary=unescapeValue(values.SUMMARY?.[0]?.value||'');const location=unescapeValue(values.LOCATION?.[0]?.value||'');const content=JSON.stringify([summary.toLowerCase(),start,location.toLowerCase()]);
    if(seenUids.has(uid)||seenContent.has(content))duplicates.push(index+1);seenUids.add(uid);seenContent.add(content);
    const reminders=[];let inAlarm=false;for(const line of event){const upper=line.toUpperCase();if(upper==='BEGIN:VALARM')inAlarm=true;else if(upper==='END:VALARM')inAlarm=false;else if(inAlarm&&upper.startsWith('TRIGGER:'))reminders.push(line.slice(line.indexOf(':')+1));}
    return {uid,summary,description:unescapeValue(values.DESCRIPTION?.[0]?.value||''),start,start_tzid:values.DTSTART[0].params.TZID||null,end:values.DTEND?.[0]?.value||'',end_tzid:values.DTEND?.[0]?.params.TZID||null,location,recurrence:values.RRULE?.[0]?.value||null,reminders,attendees:(values.ATTENDEE||[]).map(x=>x.value)};
  });
  return {count:events.length,events,duplicate_indexes:duplicates};
}

/** @param {string} text @param {number[]} indexes */
export function selectVcfRecords(text,indexes) {
  const cards=text.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n').match(/BEGIN:VCARD\n[\s\S]*?END:VCARD/gim)||[];
  const selected=indexes.map(index=>cards[index]).filter(Boolean);
  if(!selected.length)throw new Error('Select at least one contact to export.');
  return selected.join('\r\n')+'\r\n';
}

/** @param {string} text @param {number[]} indexes */
export function selectIcsEvents(text,indexes) {
  const normalized=text.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n');
  const rootStart=normalized.indexOf('BEGIN:VCALENDAR');const rootEnd=normalized.lastIndexOf('END:VCALENDAR');
  if(rootStart<0||rootEnd<=rootStart)throw new Error('Invalid VCALENDAR boundaries.');
  const body=normalized.slice(rootStart+'BEGIN:VCALENDAR'.length,rootEnd);
  const events=Array.from(body.matchAll(/BEGIN:VEVENT[^\n]*\n[\s\S]*?END:VEVENT[^\n]*/gi),match=>match[0]);
  const timezones=Array.from(body.matchAll(/BEGIN:VTIMEZONE[^\n]*\n[\s\S]*?END:VTIMEZONE[^\n]*/gi),match=>match[0]);
  const header=[];let componentDepth=0;
  for(const line of body.split('\n')){const marker=line.trim().toUpperCase();if(marker==='BEGIN:VEVENT'||marker.startsWith('BEGIN:')){componentDepth++;continue;}if(marker==='END:VEVENT'||marker.startsWith('END:')){componentDepth--;continue;}if(componentDepth===0&&line.trim())header.push(line);}
  const selected=indexes.map(index=>events[index]).filter(Boolean);
  if(!selected.length)throw new Error('Select at least one event to export.');
  return ['BEGIN:VCALENDAR',...header,...timezones,...selected,'END:VCALENDAR',''].join('\r\n');
}
