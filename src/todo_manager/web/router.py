from fastapi import APIRouter, Depends

from .deps import require_owner

public = APIRouter()
protected = APIRouter(dependencies=[Depends(require_owner)])
