# -*- coding: utf-8 -*-
"""پر کردن خودکار نوار حمایت؛ فقط روی مخزن رسمی با GitHub Action اجرا می‌شود.

موجودی USDT دو آدرس حمایت را از بلاک‌چین می‌خواند و «افزایش» موجودی نسبت به
اجرای قبلی را به raised در donate.json اضافه می‌کند. برداشت از کیف پول raised را
کم نمی‌کند. اولین اجرا فقط موجودی پایه را ثبت می‌کند. فقط کتابخانه‌ی استاندارد.
"""

import datetime
import hashlib
import json
import sys
import urllib.request
from decimal import Decimal

from donate import ADDRESSES, LOCAL_FILE

BSC_ADDRESS = ADDRESSES[0]["address"]
TRON_ADDRESS = ADDRESSES[1]["address"]
BSC_USDT = "0x55d398326f99059fF775485246999027B3197955"
TRON_USDT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
DECIMALS = {"bsc": 18, "tron": 6}
BSC_RPCS = ("https://bsc-dataseed.bnbchain.org", "https://bsc-rpc.publicnode.com")
TRON_API = "https://api.trongrid.io/wallet/triggerconstantcontract"

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def tron_to_hex(address: str) -> str:
    """آدرس base58check ترون → ۲۰ بایت هگز (با بررسی checksum)."""
    n = 0
    for ch in address:
        n = n * 58 + _B58.index(ch)
    raw = n.to_bytes(25, "big")
    body, checksum = raw[:21], raw[21:]
    if hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4] != checksum or body[0] != 0x41:
        raise ValueError("invalid TRON address")
    return body[1:].hex()


def _post(url: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "shopvpn-donate-sync"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def bsc_balance() -> int:
    data = "0x70a08231" + BSC_ADDRESS[2:].lower().rjust(64, "0")  # balanceOf(address)
    error = None
    for rpc in BSC_RPCS:
        try:
            res = _post(rpc, {"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                              "params": [{"to": BSC_USDT, "data": data}, "latest"]})
            value = res["result"]
            if len(value) != 66:
                raise ValueError(f"unexpected result: {value!r}")
            return int(value, 16)
        except Exception as exc:
            error = exc
    raise RuntimeError(f"BSC: {error}")


def tron_balance() -> int:
    res = _post(TRON_API, {
        "owner_address": TRON_ADDRESS, "contract_address": TRON_USDT,
        "function_selector": "balanceOf(address)",
        "parameter": tron_to_hex(TRON_ADDRESS).rjust(64, "0"), "visible": True,
    })
    value = res["constant_result"][0]
    if len(value) != 64:
        raise ValueError(f"unexpected result: {value!r}")
    return int(value, 16)


def apply(data: dict, balances: dict, today: str) -> bool:
    """موجودی‌های تازه را روی data اعمال می‌کند؛ True یعنی فایل باید ذخیره شود."""
    state = dict(data.get("balances") or {})
    raised = Decimal(str(data.get("raised") or 0))
    changed = False
    for chain, current in balances.items():
        previous = state.get(chain)
        if previous is not None and current > int(previous):
            raised += Decimal(current - int(previous)) / (Decimal(10) ** DECIMALS[chain])
        if previous is None or current != int(previous):
            state[chain] = str(current)
            changed = True
    if changed:
        data["balances"] = state
        data["raised"] = float(round(raised, 6))
        data["updated"] = today
    return changed


def main() -> int:
    balances, failed = {}, 0
    for chain, fetch in (("bsc", bsc_balance), ("tron", tron_balance)):
        try:
            balances[chain] = fetch()
        except Exception as exc:  # شبکه‌ی خراب نباید موجودی پایه را صفر کند
            failed += 1
            print(f"{chain}: {exc}", file=sys.stderr)
    with open(LOCAL_FILE, encoding="utf-8") as fh:
        data = json.load(fh)
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if apply(data, balances, today):
        with open(LOCAL_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    print(f"raised={data.get('raised')} goal={data.get('goal')}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
