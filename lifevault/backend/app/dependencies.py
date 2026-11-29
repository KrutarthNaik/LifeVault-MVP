import jwt
import hashlib
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from .database import get_db
from .models import DesktopBackupAgent, User
from .security import decode_access_token_claims

bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        claims = decode_access_token_claims(credentials.credentials)
        user_id = int(claims["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account no longer exists")
    if int(claims.get("security_version", 1)) != user.security_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has been revoked")
    return user


def get_backup_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    x_lifevault_agent: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    if x_lifevault_agent:
        agent = db.query(DesktopBackupAgent).filter(
            DesktopBackupAgent.credential_hash == hashlib.sha256(x_lifevault_agent.encode("utf-8")).hexdigest(),
            DesktopBackupAgent.enabled.is_(True),
        ).first()
        user = db.get(User, agent.owner_id) if agent else None
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked desktop agent credential")
        return user
    return get_current_user(credentials=credentials, db=db)


def get_desktop_agent(
    x_lifevault_agent: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> DesktopBackupAgent:
    if not x_lifevault_agent:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Desktop agent credential required")
    agent = db.query(DesktopBackupAgent).filter(
        DesktopBackupAgent.credential_hash == hashlib.sha256(x_lifevault_agent.encode("utf-8")).hexdigest(),
        DesktopBackupAgent.enabled.is_(True),
    ).first()
    if not agent:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked desktop agent credential")
    return agent
