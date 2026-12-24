import asyncio
import struct
from datetime import datetime
from bleak import BleakClient, BleakScanner
import db

TELEMETRY_UUID = "19B10001-E8F2-537E-4F6C-D104768A1214"
PACKET_FMT = "<BHhHB"  # hr(u8), spo2*10(u16), temp*100(i16), acc*100(u16), flags(u8)


def handle_notification(_sender, data: bytearray):
    if len(data) != struct.calcsize(PACKET_FMT):
        return
    hr, spo2_x10, temp_x100, acc_x100, flags = struct.unpack(PACKET_FMT, data)
    spo2 = spo2_x10 / 10.0
    temp_c = temp_x100 / 100.0
    acc_g = acc_x100 / 100.0
    finger = bool(flags & 0x01)
    fall = bool(flags & 0x02)

    db.insert_telemetry(hr, spo2, temp_c, acc_g, finger, fall)
    db.update_ble_state(last_seen=datetime.now().isoformat(timespec="seconds"))


async def run_scan():
    db.update_ble_state(status="Scanning...", scan_requested=0)
    discovered = await BleakScanner.discover(timeout=5.0, return_adv=True)
    devices = []
    for addr, (dev, adv) in discovered.items():
        name = dev.name or adv.local_name or "Unknown BLE Device"
        devices.append({"name": name, "address": addr, "rssi": adv.rssi})
    devices.sort(key=lambda d: (d["name"] != "SmartBand-XIAO", -(d["rssi"] or -120)))
    db.update_ble_state(scanned_devices=devices, status="Scan Complete")
    return devices


async def main():
    db.init_db()
    print("[BLE Worker] Started. Watching for SmartBand-XIAO...")

    while True:
        state = db.get_ble_state()

        # 1. Handle UI-triggered BLE scan
        if state["scan_requested"]:
            try:
                await run_scan()
            except Exception as exc:
                db.update_ble_state(status=f"Scan error: {exc}")
            await asyncio.sleep(1)
            continue

        # 2. Resolve target device
        target_addr = state["target_address"]
        target_name = state["target_name"] or "SmartBand-XIAO"

        try:
            device = None
            if target_addr:
                db.update_ble_state(status=f"Connecting to {target_addr}...")
                device = await BleakScanner.find_device_by_address(target_addr, timeout=6.0)
            else:
                db.update_ble_state(status=f"Searching for {target_name}...")
                device = await BleakScanner.find_device_by_name(target_name, timeout=6.0)

            if device is None:
                db.update_ble_state(status=f"{target_name} not found (retrying...)")
                await asyncio.sleep(2)
                continue

            db.update_ble_state(target_address=device.address, status=f"Connected: {device.name or target_name}")
            print(f"[BLE Worker] Connected to {device.name} ({device.address})")

            async with BleakClient(device) as client:
                await client.start_notify(TELEMETRY_UUID, handle_notification)
                while client.is_connected:
                    cur = db.get_ble_state()
                    if cur["scan_requested"] or cur["disconnect_requested"]:
                        db.update_ble_state(disconnect_requested=0)
                        break
                    await asyncio.sleep(0.5)
                await client.stop_notify(TELEMETRY_UUID)

            db.update_ble_state(status="Disconnected")
        except Exception as exc:
            print(f"[BLE Worker] Error: {exc}")
            db.update_ble_state(status=f"Reconnecting ({type(exc).__name__})")
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
