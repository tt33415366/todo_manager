from fastapi import APIRouter, Depends

from .deps import require_csrf, require_owner

public = APIRouter()
protected = APIRouter(dependencies=[Depends(require_owner)])
mutating = APIRouter(dependencies=[Depends(require_owner), Depends(require_csrf)])
