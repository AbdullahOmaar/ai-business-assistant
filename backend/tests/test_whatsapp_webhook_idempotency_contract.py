"""Static contract guard for inbound-message-scoped WhatsApp replies.

The channel intentionally has no outbound campaign subsystem yet. This test
pins every reply path that currently exists: a reply reservation must use the
provider's inbound wamid, so webhook replay cannot reserve a second message.
"""
import ast
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "app" / "whatsapp_api.py"


def test_webhook_reply_paths_use_inbound_wamid_for_idempotency():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    imports_uuid4 = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "uuid"
        and any(alias.name == "uuid4" for alias in node.names)
        for node in ast.walk(tree)
    )
    assert imports_uuid4, "fallback reservation UUID generator must be imported"

    reply_functions = {"_run_pipeline", "_run_voice_pipeline", "_process_message"}
    checked = 0
    for function in (node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))):
        if function.name not in reply_functions:
            continue
        for call in (node for node in ast.walk(function) if isinstance(node, ast.Call)):
            if not isinstance(call.func, ast.Name) or call.func.id != "_send_text":
                continue
            key = next((item.value for item in call.keywords if item.arg == "idempotency_key"), None)
            assert key is not None, f"{function.name} has an outbound reply without an idempotency key"
            expression = ast.unparse(key)
            assert "message.wamid" in expression, f"{function.name} key is not bound to inbound wamid: {expression}"
            checked += 1
    assert checked >= 7, "expected all current webhook reply paths to be covered"
