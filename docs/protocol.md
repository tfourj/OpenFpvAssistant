# Protocol

Traced from the code of DJI Assistant 2 (Consumer Drones Series) 2.1.43.0 for macOS: `DJIService` and
`libDJIGlsService.dylib`. The USB interface, packets, version and activation status were checked on a Goggles 3 with
01.00.1600 on 2026-12-30. The rest is from the code only.

## USB

DJI's vendor ID is `0x2CA3`. Assistant uses a USB serial port or a bulk interface, chosen by product ID:

| Product ID | Interface | Read | Write |
|---|---|---|---|
| `0x1020`, `0x1021` | 0 | `0x81` | `0x01` |
| `0x1022` | 2 | `0x82` | `0x01` |
| `0x1023` | 1 | `0x83` | `0x02` |
| Others | 4 | `0x85` | `0x04` |

The Goggles 3 and N3 are `0x0020`, so they use the last row. The app opens an interface only when it has both endpoints.

## Packets

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | `0x55` |
| 1 | 2 | Length in the low 10 bits, version 1 above |
| 3 | 1 | CRC-8 of bytes 0 to 2, polynomial `0x8C`, start `0x77` |
| 4 | 1 | Sender, type in the low 5 bits, index above |
| 5 | 1 | Receiver, same layout |
| 6 | 2 | Sequence number, repeated in the reply |
| 8 | 1 | `0x80` reply, `0x40` reply wanted, low 4 bits encryption mode |
| 9 | 1 | Command set |
| 10 | 1 | Command |
| 11 | n | Payload |
| 11 + n | 2 | CRC-16 of everything before, polynomial `0x8408`, start `0x3692` |

Numbers are little endian. The computer is type `0x0A`, index 1. Assistant sends its first request to type `0x1F` and
talks to whichever module answers.

On the Goggles 3 and N3 that reply has the board name but not the firmware version. These modules know more:

| Type | Index | Answers |
|---|---|---|
| `0x1C` | 3 | Version of module `2803`, Goggles 3 only |
| `0x1C` | 4 | Activation, protocol 3 |
| `0x1C` | 5 | Version of module `2805` |

Other modules refuse activation requests with result `0xE0`.

Modes 3 and 15 mask bytes 9 and up with an XOR key. Mode 2, used for activation, leaves them as they are.

## Commands

All in command set 0. Replies start with a result byte, 0 means success.

| Command | Assistant's name | Used here |
|---|---|---|
| `0x01` | `GetDeviceVersion` | Yes |
| `0x07` | `DoEnterUpgradeMode2` | |
| `0x08` | `DoUpgradePrepare2` | |
| `0x09` | `DoUpgradeDataTransmission` | |
| `0x0A` | `DoUpgradeVerify` | |
| `0x0B` | `DoDeviceReboot` | |
| `0x0C` | `GetDeviceStatus` | |
| `0x32` | Activation, the first payload byte picks the action | Status only |
| `0x41` | `DoSendUpgradeCtrlCmd` | |
| `0x4F` | `DoGetCfgFile` | |
| `0x5B` | `DoFtpSwitchCmd` | |
| `0x62` | `GetPackVersion` | |
| `0x63` | `SetContryCode` | |

Version reply: board name at 2 (16 bytes), loader version at 18, firmware version at 22, flags at 26. The firmware
version is that of module `2805`, not of the whole package.

Activation protocol request: `00` in mode 2. The reply's second byte is the protocol, 3 on the Goggles 3.

Activation status request for protocol 3: `31 31 00 00 00` in mode 2. Reply: bit 0 of byte 1 is set when activated, the serial
number's length is at 19 and the serial number at 20.

## Update

1. `0x07` enters update mode. The reply says which transfers work: FTP, packets, serial, several files, tar, copy.
2. `0x08` prepares the transfer.
3. The files go over FTP, or as numbered blocks with `0x09`.
4. `0x0A` sends an MD5 and starts the check on the device.
5. The device reports its progress, then `0x0B` restarts it.

The device checks DJI's signatures itself. Not known yet: which transfer the Goggles 3 pick, and every field of the
requests. Installing stays out until both are known, since a wrong step could leave the goggles unusable.

## Activation

1. The device sends one 154-byte block for each module.
2. Assistant sends the DJI account's login details to the device (`0x32`, action `0x35`).
3. Assistant puts the blocks in a protobuf message, wraps it in a second one, and posts it to
   `/api/v3/eagle/activation` as Base64 with an HMAC signature.
4. The reply is written back to the device with `0x32`.

```proto
message DeviceActiveV3 {
  repeated bytes contents = 1;
  string uid = 2;
  int32 product_type = 3;
  int32 sub_product_type = 4;
  string firmware_version = 5;
  string app_version = 6;
  string device_name = 7;
}
```

No update step shows up in this code. The firmware version is sent along, so DJI's server could still refuse old
firmware. Activation needs a DJI login.

A new Goggles N3 with module version 10.00.34.34, older than any version DJI lists, reports protocol 3 and not
activated. Its status reply has the same layout.
