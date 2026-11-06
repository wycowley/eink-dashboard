"""Stored tool namespaces. Builtin namespaces live in code and aren't listed here (yet)."""

from fastapi import APIRouter, status

from app.db import namespaces
from app.models import Namespace, NamespaceCreate

from .deps import DB
from .errors import found

router = APIRouter(prefix="/namespaces", tags=["namespaces"])


@router.get("")
async def list_namespaces(db: DB) -> list[Namespace]:
    return await namespaces.list_all(db)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_namespace(db: DB, data: NamespaceCreate) -> Namespace:
    # Duplicate name -> 409 (errors.py).
    return await namespaces.create(db, data)


@router.get("/{namespace_id}")
async def get_namespace(db: DB, namespace_id: str) -> Namespace:
    return found(await namespaces.get(db, namespace_id), "namespace", namespace_id)


@router.put("/{namespace_id}")
async def update_namespace(db: DB, namespace_id: str, data: NamespaceCreate) -> Namespace:
    return found(await namespaces.update(db, namespace_id, data), "namespace", namespace_id)


@router.delete("/{namespace_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_namespace(db: DB, namespace_id: str) -> None:
    # 409 if tools still belong to it.
    found(await namespaces.delete(db, namespace_id), "namespace", namespace_id)
