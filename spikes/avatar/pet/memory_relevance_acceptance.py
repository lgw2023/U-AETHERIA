"""Drive A28 synthetic recall through the signed Renderer and select the exact completed turn."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from context_preview_acceptance import basis
from live_memory_acceptance import ask_live
from local_app_acceptance import opened, run_pet
from quick_chat_acceptance import control, open_chat


def native_turn(app, core, owner, scope, query, endpoint):
    with TemporaryDirectory(dir="/tmp", prefix="a28-ui-") as temp:
        root = Path(temp)
        ui = root/"ui"/hashlib.sha256(str(core).encode()).hexdigest()
        ui.parent.mkdir(mode=0o700)
        ui.mkdir(mode=0o700)
        (ui/"chat-binding.json").write_text(json.dumps(dict(core=str(core), owner_id=owner, **scope)))
        (ui/"chat-binding.json").chmod(0o600)
        with opened(app, root) as connection:
            pet = run_pet(connection, core, "attach")
            assert open_chat(pet)["scope"] == scope
            turn, result = ask_live(pet, core, scope, query)
            assert result["turn_state"] == "completed", result["turn_state"]
            actual = endpoint.archives[query].get("memory", [])
            text = basis(pet, turn, actual[0]["content"] if actual else "本回合已启用角色记忆，未纳入记忆")
            chosen = control(pet, "inspect")["selected_turn"]
            assert chosen == {k:turn[k] for k in ("operation","turn_id")}
            assert all(item["content"] in text for item in actual)
            return result, dict(selected_turn=chosen, basis=text)
