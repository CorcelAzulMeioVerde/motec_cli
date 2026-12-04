"""Synthetic test data shaped like Dash Manager 6.51 output (no real configs in git)."""

from __future__ import annotations

import copy
import struct

from cli_anything.c1212.core import cfgfile

USERDATA = {
    "connections": {
        "devices": [{"device hw name": "C1212"}],
        "input pins": [{
            "connection": "C1212", "input": "AV 1", "pin number": "3",
            "channel": "Damper Pos FR [mm]", "default": "0,00 mm",
            "calibration": {"description": "Damper Pot", "table": {
                "input": {"unit": "volt (V)", "values": ["0,000", "5,000"]},
                "output": {"unit": "millimetre (mm)", "values": ["0,00", "120,00"]}}},
            "duplicates": [{"connection": "C1212", "input": "AV 1", "pin number": "3",
                            "channel": "Damper Pos FR Volt [V]", "default": "0,000 V",
                            "calibration": {"description": "Volts"}}],
        }],
        "internal pins": [{"connection": "C1212", "input": "5VSEN", "channel": "5V Aux Supply [V]",
                           "default": "0,000 V", "calibration": {"description": "Calibrated"}}],
        "output pins": {},
        "communications": {
            "CAN 1": {"options": {"mode": "CAN", "rate": "1M"}, "sections": [
                {"section": 1, "name": "M1_General_0x640_Version 5.1", "encrypted": False, "password": False,
                 "parameters": {"device": "Receive Message Block", "receive timeout": 2200},
                 "CAN settings": {"address format": "standard", "base address": "0x640"},
                 "received channels": {"message type": "compound", "channels": [
                     {"identifier": {"number": 0, "offset": 8, "id": 1600, "channels": [
                         {"enabled": True, "channel": "Engine Speed", "offset": 0, "length": 2,
                          "multiplier": 1, "divisor": 6, "adder": 0},
                         {"enabled": True, "channel": "Throttle Position", "offset": 6, "length": 2,
                          "multiplier": 1, "divisor": 1, "adder": 0}]}}]}},
                {"section": 2, "name": "Brake Bias Transmit", "encrypted": False, "password": False,
                 "parameters": {"device": "Transmit Message"},
                 "CAN settings": {"base address": "0x59", "transmission rate": "50 Hz"},
                 "transmitted channels": {"message type": "single", "channels": [
                     {"enabled": False, "channel": "Brake Bias Transmit", "offset": 4, "length": 2}]}},
            ]},
            "CAN 2": {"options": {"mode": "CAN", "rate": "1M"}, "sections": [
                {"section": 1, "name": "ADR2 to C1212 - Message 6", "parameters": {"device": "Receive"},
                 "CAN settings": {"base address": "0x700"},
                 "received channels": {"message type": "single", "channels": []}}]},
            "RS232-1": {"name": "Telemetry Only", "parameters": {"device": "Telemetry"},
                        "rs232 settings": {}, "channels": {}},
        },
    },
    "functions": {
        "logging": {"base rate": 1, "channels": [
            {"id": 15, "name": "G Force Lat", "rate": 100, "filter": True},
            {"id": 1, "name": "Engine Speed", "rate": 50, "filter": False}],
            "start conditions": ["Engine Speed >= 0 rpm"], "stop conditions": ["Engine Speed <= 0 rpm"]},
        "alarms": {"input": {}, "output": {}, "alarms": [
            {"number": 1, "condition": ["Engine Oil Pressure Warning True"], "race": True,
             "practice": True, "warm up": True, "message": {"text": "OIL PRES"},
             "acknowledgement": {"auto acknowledge time": 10, "redisplay time": 20},
             "warning light": "activate", "output channel": ""}]},
        "display": [{"name": "Internal Display", "channels": [{"name": "Engine Speed", "rate": "20 times/second"}],
                     "page selection": {}, "options": {"generate DBC file": True}}],
        "telemetry": {"channels": [{"id": 1, "name": "Engine Speed", "group": "Group 1", "rate": 50}]},
    },
    "calculations": {
        "constants": [{"channel": {"name": "Constant FF", "unit": "none"}, "value": "255"}],
        "user conditions": [{"number": 1, "output channel": "Reference Lap Time Reset",
                             "condition": {"activation type": "Momentary",
                                           "activate condition": ["Mark Button >= 1 (for 3,00 s)"]}}],
        "timers": [],
        "tables": {"2D": [{"input": {"channel": {"name": "Gear Neutral Switch"}, "values": ["0", "1"]},
                           "output": {"channel": {"name": "GP 1", "unit": "none"}, "values": ["0", "1000"]}}],
                   "3D": [{"X axis": {"channel": {"name": "Inlet Manifold Pressure"}, "values": ["0,0", "50,0"]},
                           "Y axis": {"channel": {"name": "Fuel Pressure"}, "values": ["0,0", "300,0"]},
                           "output": {"channel": {"name": "Fuel Pressure Alarm", "unit": "none"},
                                      "values": [["1", "1"], ["0", "1"]]}}]},
    },
}


def userdata(**changes):
    d = copy.deepcopy(USERDATA)
    for path, val in changes.items():
        cur = d
        keys = path.split("/")
        for k in keys[:-1]:
            cur = cur[int(k)] if isinstance(cur, list) else cur[k]
        last = keys[-1]
        if isinstance(cur, list):
            cur[int(last)] = val
        else:
            cur[last] = val
    return d


def config_bytes(name="Test Config", comments="- note", can=("M1_General_0x640_Version 5.1",
                 "Brake Bias Transmit", "ADR2 to C1212 - Message 6"), serial=("Telemetry Only",),
                 alarms=("OIL PRES",), check=(0x11111111, 0x22222222)) -> bytes:
    size = cfgfile.ALARM_OFF + cfgfile.ALARM_SLOTS * cfgfile.ALARM_STRIDE + 4096
    buf = bytearray(size)
    struct.pack_into("<IIIII", buf, 0, check[0], 650, check[1], 100, 79068)

    def put(off, s):
        b = s.encode("cp1252") + b"\0"
        buf[off:off + len(b)] = b
    put(cfgfile.NAME_OFF, name)
    put(cfgfile.COMMENTS_OFF, comments.replace("\n", "\r\n"))
    for i, s in enumerate(serial):
        put(cfgfile.SERIAL_OFF + i * cfgfile.SERIAL_STRIDE, s)
    for i, s in enumerate(can):
        put(cfgfile.CAN_OFF + i * cfgfile.CAN_STRIDE, s)
    for i, s in enumerate(alarms):
        put(cfgfile.ALARM_OFF + i * cfgfile.ALARM_STRIDE, s)
    tail = b"SDISPDEV\0\0\0\0Blob Table\0\0Internal Display (using Display Creator)\0\0Test Dash\0"
    buf[-len(tail) - 16:-16] = tail
    return bytes(buf)


def cc9_bytes(name="M1_General_0x640_Version 5") -> bytes:
    hdr = bytearray(256)
    hdr[:8] = b"COMSETV\0"
    struct.pack_into("<II", hdr, 8, 1, 0x100)
    hdr[16:16 + 25] = b"Communications setup file"
    chunk = bytearray(0x2060)
    chunk[:8] = b"CANI___\0"
    struct.pack_into("<II", chunk, 8, 11, 0x2060)
    chunk[16:16 + len(name)] = name.encode()
    tail = bytearray(256)
    tail[:8] = b"USERCHN\0"
    struct.pack_into("<II", tail, 8, 1, 256)
    return bytes(hdr + chunk + tail)
