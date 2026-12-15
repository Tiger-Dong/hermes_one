#!/usr/bin/env python3
"""Stable mapping tests for fingerprint-to-slot assignment."""

from dataclasses import dataclass

import pytest

from voice_controller import ServoVoiceController


@dataclass
class FakePort:
    device: str
    serial_number: str | None = None
    location: str | None = None
    vid: int | None = 0x1A86
    pid: int | None = 0x7523
    description: str = "USB Serial"
    manufacturer: str = "Test"
    product: str = "Board"
    interface: str = ""
    hwid: str = ""


@pytest.fixture(autouse=True)
def isolate_mapping(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)


def _ctrl():
    return ServoVoiceController(test_mode=True, no_feedback=True)


def test_port_fingerprint_prefers_serial_number():
    c = _ctrl()
    p = FakePort(device="/dev/cu.usb1", serial_number="ABC123")
    assert c._make_port_fingerprint(p) == "sn:ABC123"
    c.cleanup()


def test_port_fingerprint_falls_back_to_vidpid_location():
    c = _ctrl()
    p = FakePort(device="/dev/cu.usb2", serial_number=None, location="1-2")
    fp = c._make_port_fingerprint(p)
    assert fp.startswith("vidpidloc:")
    c.cleanup()


def test_slot_assignment_is_stable_for_same_fingerprint():
    c = _ctrl()
    fp = "sn:BOARD-A"

    slot1 = c._assign_slot_for_port("/dev/cu.usbA", fp)
    slot2 = c._assign_slot_for_port("/dev/cu.usbA-again", fp)

    assert slot1 == slot2
    assert c.mapping_data["port_assignments"][fp] == slot1
    c.cleanup()


def test_slot_assignment_allocates_new_slots_in_order():
    c = _ctrl()

    s0 = c._assign_slot_for_port("/dev/cu.a", "sn:A")
    s1 = c._assign_slot_for_port("/dev/cu.b", "sn:B")
    s2 = c._assign_slot_for_port("/dev/cu.c", "sn:C")

    assert (s0, s1, s2) == (0, 1, 2)
    c.cleanup()


def test_over_capacity_reuses_slot_zero_and_keeps_mapping():
    c = _ctrl()
    c._assign_slot_for_port("/dev/cu.a", "sn:A")
    c._assign_slot_for_port("/dev/cu.b", "sn:B")
    c._assign_slot_for_port("/dev/cu.c", "sn:C")

    s3 = c._assign_slot_for_port("/dev/cu.d", "sn:D")
    assert s3 == 0
    assert c.mapping_data["port_assignments"]["sn:D"] == 0
    c.cleanup()
