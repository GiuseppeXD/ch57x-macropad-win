"""
macropad.py - configurador local para mini teclados macro CH57x (VID 1189 / 514c).

Sem dependencias: usa so a biblioteca padrao do Python e as APIs de HID do
proprio Windows (hid.dll / setupapi.dll via ctypes). Nao instala driver, nao
acessa a internet, nao roda em segundo plano.

Protocolo baseado no projeto open source kriomant/ch57x-keyboard-tool (MIT):
https://github.com/kriomant/ch57x-keyboard-tool

Uso:
    python macropad.py list                      # mostra o teclado encontrado
    python macropad.py upload config.json        # grava as teclas
    python macropad.py upload config.json --dry-run   # so mostra os bytes
    python macropad.py led 0 "backlight blue"    # muda o LED (camada 0)
    python macropad.py selftest                  # confere bytes com o projeto original
"""

import argparse
import ctypes
import json
import sys
import time
from ctypes import wintypes

# --------------------------------------------------------------------------
# Tabelas (copiadas de src/keyboard/mod.rs do ch57x-keyboard-tool)
# --------------------------------------------------------------------------

MODIFIERS = {
    "ctrl": 0x01, "shift": 0x02, "alt": 0x04, "opt": 0x04, "win": 0x08, "cmd": 0x08,
    "rctrl": 0x10, "rshift": 0x20, "ralt": 0x40, "ropt": 0x40, "rwin": 0x80, "rcmd": 0x80,
}

_KEY_NAMES = (
    [chr(c) for c in range(ord("a"), ord("z") + 1)]
    + ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"]
    + ["enter", "escape", "backspace", "tab", "space", "minus", "equal",
       "leftbracket", "rightbracket", "backslash", "nonushash", "semicolon",
       "quote", "grave", "comma", "dot", "slash", "capslock"]
    + [f"f{i}" for i in range(1, 13)]
    + ["printscreen", "scrolllock", "pause", "insert", "home", "pageup", "delete",
       "end", "pagedown", "right", "left", "down", "up", "numlock",
       "numpadslash", "numpadasterisk", "numpadminus", "numpadplus", "numpadenter",
       "numpad1", "numpad2", "numpad3", "numpad4", "numpad5", "numpad6",
       "numpad7", "numpad8", "numpad9", "numpad0", "numpaddot",
       "nonusbackslash", "application", "power", "numpadequal"]
    + [f"f{i}" for i in range(13, 25)]
)
KEYS = {name: 0x04 + i for i, name in enumerate(_KEY_NAMES)}
KEYS.update({"esc": KEYS["escape"], "del": KEYS["delete"], "pgup": KEYS["pageup"],
             "pgdn": KEYS["pagedown"], "prtsc": KEYS["printscreen"]})

MEDIA = {
    "brightnessup": 0x6F, "brightnessdown": 0x70, "next": 0xB5, "previous": 0xB6,
    "prev": 0xB6, "stop": 0xB7, "play": 0xCD, "mute": 0xE2, "volumeup": 0xE9,
    "volumedown": 0xEA, "favorites": 0x182, "calculator": 0x192, "screenlock": 0x19E,
    "webhome": 0x223, "webback": 0x224, "webforward": 0x225,
}

MOUSE_BUTTONS = {"left": 0x01, "right": 0x02, "middle": 0x04}

LED_COLORS = {"red": 1, "orange": 2, "yellow": 3, "green": 4, "cyan": 5, "blue": 6, "purple": 7}

# (vid, pid) -> protocolo
SUPPORTED = {
    (0x1189, 0x8840): "884x",
    (0x1189, 0x8842): "884x",
    (0x1189, 0x8850): "884x",
    (0x514C, 0x8851): "884x",
    (0x1189, 0x8890): "8890",
}

# --------------------------------------------------------------------------
# Parser das acoes ("ctrl-c", "win-shift-s", "ctrl-a,ctrl-c", "mute", "click:left")
# --------------------------------------------------------------------------


class ConfigError(Exception):
    pass


def parse_accord(text):
    *mod_parts, last = text.strip().lower().split("-")
    mods = 0
    for p in mod_parts:
        if p not in MODIFIERS:
            raise ConfigError(f"'{p}' nao e um modificador valido em '{text}'")
        mods |= MODIFIERS[p]
    if last in KEYS:
        return mods, KEYS[last]
    if last in MODIFIERS:  # so modificador, ex.: "win"
        return mods | MODIFIERS[last], None
    raise ConfigError(f"tecla desconhecida '{last}' em '{text}'")


def parse_action(text):
    t = text.strip().lower()
    if t in MEDIA:
        return ("media", MEDIA[t])
    if t.startswith("click:"):
        btns = 0
        for b in t[6:].split("+"):
            if b not in MOUSE_BUTTONS:
                raise ConfigError(f"botao de mouse desconhecido '{b}'")
            btns |= MOUSE_BUTTONS[b]
        return ("click", btns)
    if t.startswith("wheel:"):
        delta = int(t[6:])
        if not -127 <= delta <= 127:
            raise ConfigError("wheel deve ficar entre -127 e 127")
        return ("wheel", delta)
    presses = [parse_accord(p) for p in t.split(",")]
    return ("keys", presses)


# --------------------------------------------------------------------------
# Geracao das mensagens (igual a k884x.rs / k8890.rs)
# --------------------------------------------------------------------------


def _msg(*data):
    buf = bytearray(64)
    buf[: len(data)] = bytes(b & 0xFF for b in data)
    return bytes(buf)


def bind_884x(layer, button, action):
    key_id = button + 1
    kind = {"keys": 1, "media": 2, "click": 3, "wheel": 3}[action[0]]
    m = [0x03, 0xFE, key_id, layer + 1, kind, 0, 0, 0, 0, 0]
    if action[0] == "keys":
        presses = action[1]
        if len(presses) > 18:
            raise ConfigError("sequencia longa demais (max. 18)")
        m.append(0 if len(presses) == 1 and presses[0][1] is None else len(presses))
        for mods, code in presses:
            m += [mods, code or 0]
    elif action[0] == "media":
        m += [0, action[1] & 0xFF, action[1] >> 8]
    elif action[0] == "click":
        m += [0x01, 0, action[1]]
    elif action[0] == "wheel":
        m += [0x03, 0, 0, 0, 0, action[1]]
    return [
        _msg(*m),
        _msg(0x03, 0xAA, 0xAA),
        _msg(0x03, 0xFD, 0xFE, 0xFF),
        _msg(0x03, 0xAA, 0xAA),
    ]


def bind_8890(layer, button, action):
    key_id = button + 1
    lk = lambda kind: ((layer + 1) << 4) | kind
    out = [_msg(0x03, 0xFE, layer + 1, 0x01, 0x01)]
    if action[0] == "keys":
        presses = action[1]
        if len(presses) > 5:
            raise ConfigError("sequencia longa demais para este modelo (max. 5)")
        for i, (mods, code) in enumerate([(0, 0)] + presses):
            out.append(_msg(0x03, key_id, lk(1), len(presses), i, mods, code or 0))
    elif action[0] == "media":
        out.append(_msg(0x03, key_id, lk(2), action[1] & 0xFF, action[1] >> 8))
    elif action[0] == "click":
        out.append(_msg(0x03, key_id, lk(3), action[1], 0, 0, 0, 0))
    elif action[0] == "wheel":
        out.append(_msg(0x03, key_id, lk(3), 0, 0, 0, action[1], 0))
    out.append(_msg(0x03, 0xAA, 0xAA))
    return out


def led_code(mode):
    words = mode.strip().lower().split()
    if words == ["off"]:
        return 0x00
    if len(words) != 2:
        raise ConfigError("modo de LED: off | backlight <cor> | shock <cor> | shock2 <cor> | press <cor>")
    kind, color = words
    if kind == "backlight" and color == "white":
        return 0x05
    if color not in LED_COLORS:
        raise ConfigError(f"cor desconhecida '{color}'")
    modes = {"backlight": 1, "shock": 2, "shock2": 3, "press": 4}
    if kind not in modes:
        raise ConfigError(f"modo desconhecido '{kind}'")
    return (LED_COLORS[color] << 4) | modes[kind]


def led_884x(layer, mode):
    if not 0 <= layer <= 2:
        raise ConfigError("camada do LED deve ser 0, 1 ou 2")
    return [
        _msg(0x03, 0xFE, 0xB0, layer + 1, 0x08, 0, 0, 0, 0, 0, 0x01, 0x00, led_code(mode)),
        _msg(0x03, 0xFD, 0xFE, 0xFF),
    ]


def led_8890(mode_number):
    return [
        _msg(0x03, 0xA1, 0x01),
        _msg(0x03, 0xB0, 0x18, int(mode_number)),
        _msg(0x03, 0xAA, 0xA1),
    ]


def build_upload(config, protocol):
    layers = config.get("layers")
    if not isinstance(layers, list) or not layers:
        raise ConfigError("config precisa de \"layers\": [ {\"buttons\": [...]} ]")
    if len(layers) > 3:
        raise ConfigError("no maximo 3 camadas")
    out = []
    bind = bind_884x if protocol == "884x" else bind_8890
    for li, layer in enumerate(layers):
        for bi, action in enumerate(layer.get("buttons", [])):
            if action is None:
                continue
            out += bind(li, bi, parse_action(action))
    return out


# --------------------------------------------------------------------------
# Acesso ao dispositivo via HID nativo do Windows
# --------------------------------------------------------------------------


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("InterfaceClassGuid", GUID),
                ("Flags", wintypes.DWORD), ("Reserved", ctypes.c_void_p)]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Size", wintypes.ULONG), ("VendorID", wintypes.USHORT),
                ("ProductID", wintypes.USHORT), ("VersionNumber", wintypes.USHORT)]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [("Usage", wintypes.USHORT), ("UsagePage", wintypes.USHORT),
                ("InputReportByteLength", wintypes.USHORT),
                ("OutputReportByteLength", wintypes.USHORT),
                ("FeatureReportByteLength", wintypes.USHORT),
                ("Reserved", wintypes.USHORT * 17),
                ("NumberLinkCollectionNodes", wintypes.USHORT),
                ("NumberInputButtonCaps", wintypes.USHORT),
                ("NumberInputValueCaps", wintypes.USHORT),
                ("NumberInputDataIndices", wintypes.USHORT),
                ("NumberOutputButtonCaps", wintypes.USHORT),
                ("NumberOutputValueCaps", wintypes.USHORT),
                ("NumberOutputDataIndices", wintypes.USHORT),
                ("NumberFeatureButtonCaps", wintypes.USHORT),
                ("NumberFeatureValueCaps", wintypes.USHORT),
                ("NumberFeatureDataIndices", wintypes.USHORT)]


GENERIC_WRITE = 0x40000000
FILE_SHARE_READ_WRITE = 0x3
OPEN_EXISTING = 3
INVALID_HANDLE = ctypes.c_void_p(-1).value
DIGCF_PRESENT_INTERFACE = 0x12


def _win():
    hid = ctypes.WinDLL("hid.dll")
    setup = ctypes.WinDLL("setupapi.dll")
    k32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    setup.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    setup.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
    setup.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
    setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    setup.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    k32.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    hid.HidD_GetAttributes.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDD_ATTRIBUTES)]
    hid.HidD_GetPreparsedData.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    return hid, setup, k32


def find_devices():
    """Retorna as interfaces HID dos teclados suportados (com caps)."""
    hid, setup, k32 = _win()
    guid = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    info = setup.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, DIGCF_PRESENT_INTERFACE)
    found = []
    try:
        idx = 0
        while True:
            ifd = SP_DEVICE_INTERFACE_DATA()
            ifd.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
            if not setup.SetupDiEnumDeviceInterfaces(info, None, ctypes.byref(guid), idx, ctypes.byref(ifd)):
                break
            idx += 1
            needed = wintypes.DWORD()
            setup.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(ifd), None, 0, ctypes.byref(needed), None)
            buf = ctypes.create_string_buffer(needed.value)
            ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if not setup.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(ifd), buf, needed, None, None):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            low = path.lower()
            if "vid_1189" not in low and "vid_514c" not in low:
                continue
            h = k32.CreateFileW(path, 0, FILE_SHARE_READ_WRITE, None, OPEN_EXISTING, 0, None)
            if h in (None, INVALID_HANDLE):
                continue
            try:
                attrs = HIDD_ATTRIBUTES()
                attrs.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
                hid.HidD_GetAttributes(h, ctypes.byref(attrs))
                pp = ctypes.c_void_p()
                caps = HIDP_CAPS()
                if hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
                    hid.HidP_GetCaps(pp, ctypes.byref(caps))
                    hid.HidD_FreePreparsedData(pp)
            finally:
                k32.CloseHandle(h)
            found.append({
                "path": path, "vid": attrs.VendorID, "pid": attrs.ProductID,
                "usage_page": caps.UsagePage, "usage": caps.Usage,
                "out_len": caps.OutputReportByteLength,
            })
    finally:
        setup.SetupDiDestroyDeviceInfoList(info)
    return found


def pick_device():
    devs = find_devices()
    if not devs:
        raise SystemExit("Nenhum teclado CH57x (VID 1189/514c) encontrado. Esta plugado?")
    # Interface de configuracao = a que aceita relatorios de saida >= 64 bytes
    cands = [d for d in devs if d["out_len"] >= 64]
    cands.sort(key=lambda d: d["usage_page"] < 0xFF00)  # vendor-defined primeiro
    if not cands:
        raise SystemExit("Teclado encontrado, mas sem interface de configuracao. Rode 'list' e me mande a saida.")
    d = cands[0]
    proto = SUPPORTED.get((d["vid"], d["pid"]))
    if proto is None:
        raise SystemExit(f"Modelo {d['vid']:04x}:{d['pid']:04x} ainda nao suportado (protocolo desconhecido).")
    return d, proto


def send(device, messages, verbose=False):
    _, _, k32 = _win()
    h = k32.CreateFileW(device["path"], GENERIC_WRITE, FILE_SHARE_READ_WRITE, None, OPEN_EXISTING, 0, None)
    if h in (None, INVALID_HANDLE):
        raise SystemExit(f"Nao consegui abrir o teclado (erro {ctypes.get_last_error()}). Feche o software do fabricante.")
    try:
        size = device["out_len"]
        # Formato 1: m[0] = 0x03 funciona como report ID (caso mais comum).
        # Formato 2: interface sem report ID -> byte 0 na frente dos 64 bytes.
        prefixes = [b"", b"\x00"]
        for m in messages:
            for i, prefix in enumerate(prefixes):
                buf = (prefix + m + bytes(size))[:size]
                written = wintypes.DWORD()
                if k32.WriteFile(h, buf, size, ctypes.byref(written), None):
                    prefixes = [prefix]  # fixa o formato que funcionou
                    break
                err = ctypes.get_last_error()
                if i == len(prefixes) - 1:
                    raise SystemExit(f"Falha ao escrever no teclado (erro {err}).")
            if verbose:
                print("  >", _hex(m))
            time.sleep(0.02)
    finally:
        k32.CloseHandle(h)


# --------------------------------------------------------------------------
# Self-test: vetores esperados copiados dos testes do projeto original
# --------------------------------------------------------------------------


def _hex(m):
    end = len(m.rstrip(b"\0"))
    return " ".join(f"{b:02x}" for b in m[:max(end, 1)])


def selftest():
    def check(name, got, expected):
        exp = [_msg(*e) for e in expected]
        ok = got == exp
        print(("OK   " if ok else "FALHA"), name)
        if not ok:
            for g in got:
                print("     got", _hex(g))
        return ok

    tail = [(3, 0xAA, 0xAA), (3, 0xFD, 0xFE, 0xFF), (3, 0xAA, 0xAA)]
    r = [
        check("884x ctrl-a", bind_884x(0, 0, parse_action("ctrl-a")),
              [(3, 0xFE, 1, 1, 1, 0, 0, 0, 0, 0, 1, 1, 4)] + tail),
        check("884x volumeup", bind_884x(0, 1, parse_action("volumeup")),
              [(3, 0xFE, 2, 1, 2, 0, 0, 0, 0, 0, 0, 0xE9, 0)] + tail),
        check("884x click:left", bind_884x(0, 2, parse_action("click:left")),
              [(3, 0xFE, 3, 1, 3, 0, 0, 0, 0, 0, 1, 0, 1)] + tail),
        check("884x wheel:3", bind_884x(0, 4, parse_action("wheel:3")),
              [(3, 0xFE, 5, 1, 3, 0, 0, 0, 0, 0, 3, 0, 0, 0, 0, 3)] + tail),
        check("884x led backlight cyan", led_884x(0, "backlight cyan"),
              [(3, 0xFE, 0xB0, 1, 8, 0, 0, 0, 0, 0, 1, 0, 0x51), (3, 0xFD, 0xFE, 0xFF)]),
        check("8890 ctrl-a", bind_8890(0, 0, parse_action("ctrl-a")),
              [(3, 0xFE, 1, 1, 1), (3, 1, 0x11, 1), (3, 1, 0x11, 1, 1, 1, 4), (3, 0xAA, 0xAA)]),
        check("8890 volumeup", bind_8890(0, 1, parse_action("volumeup")),
              [(3, 0xFE, 1, 1, 1), (3, 2, 0x12, 0xE9, 0), (3, 0xAA, 0xAA)]),
    ]
    assert led_code("off") == 0 and led_code("backlight white") == 5
    assert led_code("press purple") == 0x74 and led_code("shock2 green") == 0x43
    assert parse_accord("win-shift-s") == (0x0A, KEYS["s"])
    assert parse_accord("win") == (0x08, None)
    assert KEYS["f13"] == 0x68 and KEYS["f24"] == 0x73 and KEYS["f12"] == 0x45
    print("OK    codigos de LED, modificadores e F13-F24")
    print("\nTudo certo." if all(r) else "\nHa falhas!")
    return all(r)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main():
    ap = argparse.ArgumentParser(description="Configurador local para mini teclados CH57x")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="lista o teclado e suas interfaces HID")
    up = sub.add_parser("upload", help="grava o mapeamento de um arquivo JSON")
    up.add_argument("config")
    up.add_argument("--dry-run", action="store_true", help="so mostra os bytes, nao envia")
    up.add_argument("--protocol", choices=["884x", "8890"], help="forca o protocolo (para --dry-run)")
    led = sub.add_parser("led", help='muda o LED: led 0 "backlight blue"  (modelo 8890: led <numero>)')
    led.add_argument("args", nargs="+")
    led.add_argument("--dry-run", action="store_true")
    sub.add_parser("selftest", help="confere a geracao de bytes")
    a = ap.parse_args()

    try:
        if a.cmd == "selftest":
            sys.exit(0 if selftest() else 1)

        if a.cmd == "list":
            devs = find_devices()
            if not devs:
                print("Nenhum teclado CH57x encontrado.")
            for d in devs:
                proto = SUPPORTED.get((d["vid"], d["pid"]), "nao suportado")
                print(f"{d['vid']:04x}:{d['pid']:04x}  usagePage=0x{d['usage_page']:04x}  "
                      f"usage=0x{d['usage']:02x}  out={d['out_len']:>2}  protocolo={proto}")
            return

        if a.cmd == "upload":
            with open(a.config, encoding="utf-8") as f:
                config = json.load(f)
            if a.dry_run:
                proto = a.protocol or "884x"
                for m in build_upload(config, proto):
                    print(_hex(m))
                if "led" in config and proto == "884x":
                    for m in led_884x(config["led"].get("layer", 0), config["led"]["mode"]):
                        print(_hex(m))
                return
            dev, proto = pick_device()
            msgs = build_upload(config, proto)
            print(f"Teclado {dev['vid']:04x}:{dev['pid']:04x} (protocolo {proto}) - enviando {len(msgs)} mensagens...")
            send(dev, msgs)
            if "led" in config:
                if proto == "884x":
                    send(dev, led_884x(config["led"].get("layer", 0), config["led"]["mode"]))
                else:
                    send(dev, led_8890(config["led"]["mode"]))
            print("Pronto! Configuracao gravada no teclado.")
            return

        if a.cmd == "led":
            if a.dry_run:
                msgs = led_884x(int(a.args[0]), " ".join(a.args[1:]))
                for m in msgs:
                    print(_hex(m))
                return
            dev, proto = pick_device()
            msgs = led_884x(int(a.args[0]), " ".join(a.args[1:])) if proto == "884x" else led_8890(a.args[0])
            send(dev, msgs)
            print("LED atualizado.")
    except ConfigError as e:
        raise SystemExit(f"Erro na configuracao: {e}")


if __name__ == "__main__":
    main()
