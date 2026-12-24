import asyncio
from aiogram import Router, types, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from modules.proxmox.api import proxmox
from core.sender import safe_callback_answer, safe_edit_text
from core.messages.proxmox import (
    get_proxmox_clone_error_text,
    get_proxmox_clone_id_nan_text,
    get_proxmox_clone_name_prompt_text,
    get_proxmox_clone_starting_text,
    get_proxmox_clone_success_text,
    get_proxmox_clone_title_text,
)

router = Router(name="proxmox_clone_router")

class ProxmoxCloneState(StatesGroup):
    waiting_for_new_id = State()
    waiting_for_new_name = State()

@router.callback_query(F.data.startswith("cmd_clone_"))
async def start_proxmox_clone(callback: CallbackQuery, state: FSMContext):
    raw = callback.data.removeprefix("cmd_clone_")
    node_name, vmid, vm_type = raw.rsplit("_", 2)
    
    await state.update_data(
        node_name=node_name,
        src_vmid=vmid,
        vm_type=vm_type,
        is_lxc=(vm_type == 'lxc')
    )
    
    await state.set_state(ProxmoxCloneState.waiting_for_new_id)
    await callback.message.answer(
        get_proxmox_clone_title_text(vm_type, vmid, node_name),
        parse_mode="HTML"
    )
    await safe_callback_answer(callback)

@router.message(ProxmoxCloneState.waiting_for_new_id)
async def process_clone_id(message: types.Message, state: FSMContext):
    new_id = (message.text or "").strip()
    if not new_id.isdigit():
        await message.answer(get_proxmox_clone_id_nan_text())
        return
        
    await state.update_data(new_id=new_id)
    await state.set_state(ProxmoxCloneState.waiting_for_new_name)
    await message.answer(get_proxmox_clone_name_prompt_text(), parse_mode="HTML")

@router.message(ProxmoxCloneState.waiting_for_new_name)
async def process_clone_name(message: types.Message, state: FSMContext):
    new_name = (message.text or "").strip()
    if not new_name:
        await message.answer(get_proxmox_clone_name_prompt_text(), parse_mode="HTML")
        return
    data = await state.get_data()
    await state.clear()
    
    node_ref = data['node_name']
    src_vmid = data['src_vmid']
    new_id = data['new_id']
    is_lxc = data['is_lxc']

    from modules.proxmox.api import proxmox_manager
    client, real_node = proxmox_manager.parse_node_ref(node_ref)
    api_client = client or proxmox

    status_msg = await message.answer(get_proxmox_clone_starting_text())
    try:
        await asyncio.to_thread(api_client.clone_vm, real_node, src_vmid, new_id, new_name, is_lxc)
        await safe_edit_text(status_msg, get_proxmox_clone_success_text(new_id, new_name))
    except Exception as e:
        await safe_edit_text(status_msg, get_proxmox_clone_error_text(e))
