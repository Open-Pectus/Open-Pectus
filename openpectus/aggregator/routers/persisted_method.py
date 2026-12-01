import logging

import openpectus.aggregator.routers.dto as Dto
from fastapi import APIRouter
from openpectus.aggregator.data import database
from openpectus.aggregator.data.repository import PersistedMethodRepository
from openpectus.aggregator.routers.auth import UserRolesValue, has_access

logger = logging.getLogger(__name__)
router = APIRouter(tags=["persisted_method"])


# @router.post('/persisted_methods/{unit_id}', response_model_exclude_none=True)
# async def save_persisted_method(unit_id: str, persisted_method_dto: Dto.PersistedMethod, user_roles: UserRolesValue,
#                                 agg: Aggregator = Depends(agg_deps.get_aggregator)):
#     process_unit = get_registered_engine_data_or_fail(unit_id, user_roles, agg)
#     with database.create_scope():
#         persisted_method_repo = PersistedMethodRepository(database.scoped_session())
#         model = persisted_method_dto.to_model()
#         model.required_roles = process_unit.required_roles
#         persisted_method_repo.store_persisted_method(model)
#     # await agg.from_frontend.save_persisted_method(persisted_method=persisted_method_dto.to_model(), user_roles=user_roles)


@router.get('/persisted_methods', response_model_exclude_none=True)
async def get_persisted_methods(user_roles: UserRolesValue) -> list[Dto.PersistedMethod]:
    repo = PersistedMethodRepository(database.scoped_session())
    persisted_methods_data = repo.get_persisted_methods_list()
    persisted_methods_dtos: list[Dto.PersistedMethod] = []
    for persisted_method_data in persisted_methods_data:
        persisted_method_model = persisted_method_data.to_model()
        if not has_access(persisted_method_model, user_roles):
            continue
        persisted_methods_dtos.append(Dto.PersistedMethod.from_model(persisted_method_model))
    return persisted_methods_dtos


@router.delete('/persisted_methods/{persisted_method_id}', response_model_exclude_none=True)
async def delete_persisted_method(persisted_method_id: int):
    repo = PersistedMethodRepository(database.scoped_session())
    repo.delete_persisted_method(persisted_method_id)
