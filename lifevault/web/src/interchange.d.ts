export type ContactPreview = {
  count: number;
  duplicate_indexes: number[];
  contacts: Array<{
    name: string;
    phones: string[];
    emails: string[];
    addresses: Array<{po_box:string;extended:string;street:string;locality:string;region:string;postal_code:string;country:string}>;
    organization: string[];
    notes: string[];
    birthdays: string[];
    photo_present: boolean;
  }>;
};
export type CalendarPreview = {
  count: number;
  duplicate_indexes: number[];
  events: Array<{
    uid: string;
    summary: string;
    description: string;
    start: string;
    start_tzid: string | null;
    end: string;
    end_tzid: string | null;
    location: string;
    recurrence: string | null;
    reminders: string[];
    attendees: string[];
  }>;
};
export function parseVcf(text:string):ContactPreview;
export function parseIcs(text:string):CalendarPreview;
export function selectVcfRecords(text:string,indexes:number[]):string;
export function selectIcsEvents(text:string,indexes:number[]):string;
