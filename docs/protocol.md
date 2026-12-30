<img src="../src/openfpvassistant/web/icon.svg" alt="OpenFpvAssistant icon" width="72">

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
| `0x09` | `DoUpgradeDataTransmission` | Update, O4 Air Unit |
| `0x0A` | `DoUpgradeVerify` | Update, O4 Air Unit |
| `0x0B` | `DoDeviceReboot` | After activation, O4 Air Unit |
| `0x0C` | `GetDeviceStatus` | |
| `0x32` | Activation, the first payload byte picks the action | Status only |
| `0x41` | `DoSendUpgradeCtrlCmd` | |
| `0x4F` | `DoGetCfgFile` | Installed release and config |
| `0x5B` | `DoFtpSwitchCmd` | |
| `0x62` | `GetPackVersion` | |
| `0x63` | `SetContryCode` | |
| `0x82` | `DoDeviceRegisterAck` | |
| `0x83` | `DoEnterUpgrade` | Update |
| `0x84` | `DoNegotiateUpgradeInfo` | Update |
| `0x85` | `DoCheckAndUpgrade` | Update |

Version reply: board name at 2 (16 bytes), loader version at 18, firmware version at 22, flags at 26. The firmware
version is that of module `2805`, not of the whole package.

Installed release request: `04 00000000 FFFFFFFF` to `0x0F`:2. The reply has a length at 1, the remaining size at 5 and
the release at 9, lowest part first, so `00 10 00 01` is 01.00.1600. This layout is from the code only.
A new N3 did not answer it. Assistant then uses 00.00.0000, also in the activation request.

Installed config request, to the updater: `01`, the start (4 bytes) and the size (4 bytes). A Goggles 3 sends at most 256
bytes at once. The reply has the size at 1, the bytes left after it at 5 and the data at 9. `0xCF` means there is none.
The config is the signed one of the installed version, with its anti-rollback level. This is from the code of the
Goggles 3 updater. [TinkerGlass](https://github.com/tinkerglass-org/tinkerglass) sends the same request to a Goggles 3
and N3 to read their release. An N3 with 01.00.0900 answered this app too.

Activation protocol request: `00` in mode 2. The reply's second byte is the protocol, 3 on the Goggles 3.

Activation status request for protocol 3: `31 31 00 00 00` in mode 2. Reply: bit 0 of byte 1 is set when activated, the
serial number's length is at 19 and the serial number at 20.

## Update

From the code of Assistant and of the updater on a Goggles 3 with 01.00.1600. These updates of a Goggles N3 worked:

| From | To | System |
|---|---|---|
| 01.00.0100 | 01.00.0900 | macOS |
| 01.00.0900 | 01.00.1000 | Windows, driver from DJI Assistant 2 |
| 01.00.1000 | 01.00.0900 | Windows, WinUSB |
| 01.00.0900 | 01.00.1500 | Linux |

The updater is module `0x1C`:5.

1. `0x83` enters update mode. Two bytes of flags in the reply say which transfers work: bit 0 is FTP, bit 1 packets
   and bit 2 slow packets. A third byte is the package type, 1 if it is missing.
2. With package type 3, the signed config and all modules are packed into one tar. Otherwise the config is sent first
   and then every module on its own.
3. `0x84` prepares the transfer. With FTP, the reply says where to upload to: the IP address at 1 (4 bytes, lowest
   part first), 2 bytes that are probably the port, and the file name at 7 (64 bytes).
4. The files go over FTP, or as packets with `0x2A`.
5. `0x85` starts the update. Assistant always leaves the MD5 zero, and the Goggles 3 updater does not look at it in
   modes 4 and 5. The reply is 6 once the update runs, or 0.
6. The device reports its progress with `0x42` and restarts on its own. Once it reports the end, Assistant stops the
   reports with `0x41`. It waits up to 20 minutes for each report.

| Command | Size | Payload |
|---|---|---|
| `0x83` | 1 | Mode. Assistant sends 4, or 5 to force an update |
| `0x84` | 12 | 0, total size at 1 (8 bytes), the chosen transfer flag at 9 (2 bytes), package type at 11 |
| `0x85` | 16 | The MD5 |

`0x83` and `0x84` can also answer `0xC8`, then Assistant asks again after a second, or `0xC7`, then it waits and goes on.
The seconds to wait are at 3 in the reply to `0x83` and at 1 in the one to `0x84`, 8 bytes each. `0xCC` means that the
battery is too low.

`0x07`, `0x08` and `0x0A` are the older versions and do not work for goggles. On a Goggles 3, `0x07` always starts an
internal update, mode 0. `0x0A` then checks the MD5 of an internal package that does not exist here, and answers `0x01`
for that and most other errors. An N3 took all files of 01.00.0900 and then answered `0x0A` with `0x01`.

The goggles also push `0x82` with 64 bytes every second to register with the computer. Assistant answers with its name
and an ID. This app does not. On a Goggles 3, the update commands do not depend on it.

A Goggles N3 answered `0x07` with `00 02 00` after 1.5 seconds, so it only takes packets, with package type 1. No new
network link showed up on the Mac within 12 seconds. The Goggles 3 settings name `192.168.60.2` and
`/blackbox/upgrade` for FTP.

The first byte of `0x2A` is the action:

| Action | Payload after it |
|---|---|
| 1 | Starts a file: size (4 bytes), length of the name plus 1, name, a zero, then the option `00 01 01` |
| 4 | One block: its number (4 bytes, from 0), then the data. It gets no reply |
| 3 | Ends a file: its MD5, which the goggles compare |

The option has a type (0), the length of its value (1) and the value. In the Goggles 3 firmware, bit 0 of the value turns
on the reports below.

The reply to a start has the block size at 1 (2 bytes), the number of blocks that may be on their way at 3 (2 bytes),
an unknown byte at 5 and at 6 a 1 if the reports are on. More can follow. The config is sent as `zv300.cfg.sig`, modules under their names in the config.

While a file arrives, a Goggles 3 reports about every 0.1 seconds. The reports are marked as replies to `0x2A` but
answer no request, so only their length tells them apart:

| At | Size | Contents |
|---|---|---|
| 0 | 1 | Result, 0 if all is well |
| 1 | 4 | Newest block that arrived, -1 before the first |
| 5 | 8 each | Missing blocks before it: the first one and how many, up to 100 entries |

The goggles only keep one window of blocks after the first missing one. Missing blocks at the very end are not listed.
Assistant starts with a quarter of the window or less. In one mode it halves that when blocks get lost, down to 512, and
adds 256 with every report without losses.

A Goggles N3 took its config of 3360 bytes in blocks of 980, with a window of 5000. The option was
missing then and no reports came, so the reply to the end was the only sign that the file arrived. That was `0xF2` with a
block left out and `0xF5` without any blocks. The file can then be started again. The module of 222 MB stalled without the
option. With it, the reports came and all 222 MB arrived in 33 seconds.

The N3 has a USB network interface of the RNDIS kind, interfaces 0 and 1. macOS has no driver for it, so Assistant comes
with the HoRNDIS kernel extension. This app talks to the interface directly instead, with its own small TCP client. On
Linux, the system's driver is taken off the interface meanwhile.

The goggles are `192.168.60.2` and the computer can use any other address there. Their FTP server on port 21 also runs
outside update mode. On the N3 it greets with `220 Hello!`. Uploading was not tried.

Entering clears the leftovers of earlier updates. There is no command to leave: the state is only kept in memory, so a
restart ends it. The Goggles 3 settings have no timeout for it, and a new `0x83` is accepted meanwhile.

A progress report has 3 bytes and then 8 for every module:

| At | Size | Contents |
|---|---|---|
| 0 | 1 | Stage: 3 updating, 4 finished, 6 restarting |
| 1 | 1 | Percent, or the reason once finished |
| 2 | 1 | Number of modules in the lowest 5 bits |
| 3 | 1 | Module, packed like an address |
| 9 | 1 | State of the module. Assistant treats 3 and everything from `0x33` as an error |
| 10 | 1 | Percent of the module |

The N3 answered `0x85` with 6 after 3 seconds and then reported every second. It restarted once, at 45 percent, was back
16 seconds later and went on with stage 3. It ended with stage 4 and reason 1, 107 seconds after the start. Stage 6 did
not come.

Reasons 1 and 25 mean success. A Goggles 3 only sends 1, or 2 for any failure. Assistant also knows 3 for damaged
firmware, 4 for the same version, 5 for cancelled, 6 for a timeout, 8 for the wrong device and 9 for a version that is
too old.

The FTP server needs a user and a password, which it compares with `/etc/ftp.conf`. A Goggles 3 with 01.00.1600 does not
have that file, so its server refuses every login. Assistant sets the same login for the Goggles 3 and N3. An N3 refused
it outside update mode, which does not matter for updates, since the N3 does not offer FTP for them.

Assistant uses the same update method for the Goggles 3 and N3. The device checks DJI's signatures itself.

`update` accepts a Goggles 3, a Goggles N3, both O4 Air Units or a pretend device. The pretend ones follow these notes and
so cannot prove them right. The goggles' side was read from a Goggles 3. What an N3 did is in the text above. The
layout of `0x0C` is not known, so it is not sent.

### O4 Air Unit

Reading and updating worked on a Pro. Which of the ways below it used was not noted. The other Air Unit was not tried.
The O4 Air Unit is `za530` and the O4 Air Unit Pro is `za5305`. DJI names the Pro nowhere next to its
ID, but the versions and dates in its list are those of the Pro in DJI's release notes. Each has its own firmware, and
Assistant treats both the same, so all of this is meant for both.

Their only module is `0802`, which is also the updater, `0x08`:2. Assistant updates them with the same code as the
goggles. What an Air Unit answers to `0x83` is not known, so this app follows the
flags in its reply: packets if it offers them, otherwise slow packets.

For slow packets, Assistant always packs the signed config and the module into one plain tar, config first:

| Step | Command | Payload |
|---|---|---|
| Enter | `0x83` | 4 |
| Prepare | `0x84` | 0, total size of the files (8 bytes), 4 (2 bytes), package type. The size is that of the tar only for package type 3. The reply has the block size at 1 (2 bytes) |
| Send | `0x09` | 0, block number (4 bytes, from 0), length (2 bytes), data |
| Start | `0x85` | 16 zero bytes |

Assistant waits for the reply to each block. It has the newest block that arrived at 1 (4 bytes), and Assistant goes on
after that one. `0xF0` means that a block did not follow the newest one. Other codes end the update.

If an Air Unit refuses mode 4 or offers neither way, this app uses the steps of [E3T Flasher](https://e3tfw.aquamc.cc/),
a web page that updates these devices. It does not mention the Pro. The module is then sent alone, without the config. A low battery or a busy
device does not lead here:

| Step | Command | Payload |
|---|---|---|
| Enter | `0x83` | `00 00`. Bit 2 of the flags in the reply has to be set |
| Prepare | `0x84` | 1, size of the module (8 bytes), 4 (2 bytes), 0 |
| Send | `0x09` | As above, up to 1000 bytes |
| Start | `0x0A` | 0, MD5 of the module. `0xF7` means that the update runs |

On a Goggles 3, two bytes for `0x83` start an internal update, mode 0. There, only blocks that ask for a reply get one,
and a block that does not follow the newest one is always answered and thrown away. This way asks for a reply after
every 32 blocks.

Since no config is sent this way, the one the device keeps may be outdated. This app shows its release only if the
module version in it is the installed one.

An Air Unit may restart before it reports the end. If it sends no report for 30 seconds after that, this app compares
its version with the one that was sent.

### Restarts and failures

From the Goggles 3 updater and its `upgrade.json`. An N3 may differ.

- The system is updated with Android's A/B method, which writes to the unused copy. The other modules have no such note.
- The goggles save the current step and the computer's address. After a restart they go on and send reports again.
- After an unexpected restart they try again, up to 3 times. A failed update is not repeated.
- Updates are refused below 20 percent battery.
- Versions with a lower anti-rollback level are refused, see below.

Assistant has no separate repair for these goggles. If their modules do not match, the goggles can ask for a consistency
update, and Assistant then sends the whole version again. Otherwise installing a version again is the only way it has.
That needs goggles that still start and answer over USB. Assistant sends the restart command `0x0B` only to other
devices.

### Anti-rollback

The level is `antirollback` in the config. The device enforces it, so an app cannot get around it:

- The updater compares the config with a level in secure storage before it installs.
- Android's update engine compares the image header with the level in RPMB, memory that cannot be reset.
- After a successful update the stored level is raised.

Assistant only leaves versions with a lower level out of its list. This app refuses them before sending anything, if the
device gave its installed config. `antirollback_ext` has levels for single countries, such as `cn:0`. Assistant also
checks the one for the country it is used in. This app does not know the country and leaves that to the device.

| Product | Level in DJI's list on 2026-12-30 |
|---|---|
| Goggles 3 and N3 | 0 in all versions |
| O4 Air Unit | 0 up to 01.00.0300, 1 from 01.00.0400 |
| O4 Air Unit Pro | 0 up to 01.00.0300, 1 from 01.00.0400, 2 from 01.00.0600 |

## Activation

Steps 1 to 5 activated a Goggles N3 with DJI's server on 2026-12-30, with `00.00.0000` as the release. The N3 sent one
block, and the signed one was 160 bytes. Step 6 and the refusals are from the code only.
`activate --demo` runs them on a pretend device, which follows these notes and so cannot prove them right. This is
protocol 3, which Assistant uses for the Goggles 3, the N3 and both O4 Air Units. It was not tried on a Goggles 3 or an
Air Unit yet. All messages are command `0x32`, and the first payload byte is the action.

1. The goggles push an activation request (`0x33`).
2. Assistant answers with the account's user ID (`0x35`). Without a login it stays silent.
3. The goggles push one 154-byte block per module (`0x36`). Byte 38 tells the modules apart. The N3 takes just over a
   second, and Assistant sets no short limit.
4. Assistant posts the blocks to DJI.
5. Each block in DJI's reply is written to the goggles as is. DJI's server makes these, so activation can't work
   offline.
6. Assistant sets the country code. It then restarts only `wm169`, `wm1695_vt`, `za530`, `za5305` and `wa520`, with
   command `0x0B` and 14 zero bytes to `0x08`:1. The Goggles 3 and N3 are not restarted, and the N3 reported it was
   activated without a restart.

This app does not set the country code. Assistant gets the country from DJI's location lookup, and the code picks the
radio rules, so a wrong one could change what the radio may do. Goggles get it with `0x63`. Air Units get it with
command `0x30` of command set 7, sent to `0x09`:0.

| Product | Asked module | Product type | Sub type | Device name |
|---|---|---|---|---|
| Goggles N3, `zv300` | `0x1C`:4 | 135 | 156 | `zv300_gl` |
| Goggles 3, `zv902` | `0x1C`:4 | 153 | 156 | `zv902_gl` |
| O4 Air Unit, `za530` | `0x08`:4 | 140 | 136 | `za530` |
| O4 Air Unit Pro, `za5305` | `0x08`:4 | 141 | 136 | `za5305` |

Request from the goggles, `0x33`:

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | `0x33` |
| 1 | 4 | `0x33` again |
| 5 | 16 | Nonce, all zero on the N3 |
| 21 | 1 | Unnamed, kept by Assistant, 1 on the N3 |
| 22 | 1 | Serial number length |
| 23 | 32 | Serial number |

Answer from Assistant, `0x35`:

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | `0x35` |
| 1 | 4 | `0x35` again |
| 5 | 1 | Serial number length |
| 6 | 32 | Serial number |
| 38 | 16 | Nonce |
| 54 | 4 | Unix time |
| 58 | 28 | Never set by Assistant |
| 86 | 1 | User ID length |
| 87 | 48 | User ID |

Block from the goggles, `0x36`, as the N3 sends it:

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | `0x36` |
| 1 | 4 | `0x36` again |
| 5 | 1 | Serial number length |
| 6 | 32 | Serial number |
| 38 | 1 | Module, `0x08` on the N3 |
| 39 | 16 | Unknown, the first byte was zero |
| 55 | 50 | Zero |
| 105 | 1 | User ID length |
| 106 | 19 | User ID, zero from there to 137 |
| 138 | 16 | Unknown, perhaps a signature |

### Server

`POST https://active.dji.com/api/v3/eagle/activation`, form field `data`: a `RootData` message in Base64. The
`Signature` header is the HMAC-SHA1 of `data=` and the Base64 text, in uppercase hex, with a key from Assistant's code.
That key is not in this repository.

```proto
message RootData {
  int32 version = 1;             // 3
  EncryptionType encryption = 2; // AES, though no encryption was found
  PlatformType platform = 3;     // PC
  string app_key = 4;            // empty
  int32 app_version = 5;
  int32 plaintext_len = 6;       // not set
  bytes content = 7;             // DeviceActiveV3
  string cmd = 8;                // not set
  int32 timestamp = 9;
  string signature = 10;         // not set
}

message DeviceActiveV3 {
  repeated bytes contents = 1; // the 154-byte blocks
  string uid = 2;
  int32 product_type = 3;      // 135 for the N3
  int32 sub_product_type = 4;  // 156 for the N3, activation module 4 << 5 | 0x1C
  string firmware_version = 5; // installed release, such as 01.00.1600
  string app_version = 6;      // 2.1.43.0
  string device_name = 7;      // zv300_gl
}
```

The reply is JSON. `status` 200 means success, and `message` then holds a `RootData` in Base64 with the new blocks.

### Refusals

| `ERROR_STEP_CODE` | Failed at |
|---|---|
| 1 | The goggles sent no blocks |
| 2 | Server unreachable, or its `status` was not 200 |
| 3 | Reading the reply's `RootData` |
| 4 | Reading the reply's `DeviceActiveV3` |
| 5 | The goggles refused a block |
| 6 | The reply had no blocks |

For a server refusal, `ERROR_SUB_CODE` is the server's `status`. Assistant has no list of what each value means.

The activation code has no check for old firmware and no update step. The firmware version is sent along, so DJI's
server could still refuse it.

### Login

Traced from the code, and it worked with DJI's server on 2026-12-30. Assistant uses its own form, not a DJI web page. It posts `userName`, `password`, `areaCode` and,
when asked, `captchaTicket` to `https://account-api.dji.com/apis/apprest/v1/user_login`. The password is sent as typed,
over HTTPS. `areaCode` is `86` for Chinese phone numbers and empty for email addresses.

| Header | Value |
|---|---|
| `AppId-Mc` | `DjiAssistantConsumer` |
| `ClientName-Mc` | `mac-`, macOS version, `-2.1.43.0` |
| `DeviceId-Mc` | A random UUID Assistant keeps |
| `InvokeId-Mc` | A new UUID for each request |
| `Timestamp-Mc` | Unix time in milliseconds |
| `Sign-Mc` | Base64 HMAC-SHA1 of the names and values above in this order, with no separators |

The reply is JSON. `code` 0 comes with `token` and `user_id` in `data`, which Assistant stores encrypted in its
settings. Later starts renew the token with `/apis/apprest/v1/token`.

| Code | Meaning in Assistant's form |
|---|---|
| 305 | Wrong password |
| 502 | Wrong email address |
| 515 | Wrong account or password |
| 521, 523 | Account locked |
| 524, 526 | Wrong captcha |
| 604, 605 | Captcha needed |

DJI's server decides when a captcha is needed. The first real sign in from this app, on 2026-12-30, got 605.

### Captcha

From the code only. The requests go to the same host with the same headers as the login:

| Path | Sent | Used from `data` |
|---|---|---|
| `/apis/apprest/v1/init_data` | `captchaModule` = `AppLogin` | `captchaConfig.AppLogin`: `captchaSwitch`, `captchaList` |
| `/apis/apprest/v1/validate_captcha` | `captchaType`, `captchaModule` and the result | `captchaTicket`, sent with the login |

With `captchaSwitch` on, Assistant shows the captcha before it sends the login. It uses the first entry in `captchaList`:

| `captchaType` | Shown as | Result field |
|---|---|---|
| `googleCaptcha` | `https://account.djicdn.com/google_captcha_v2_electron.min.html` in a frame | `gRecaptchaResponse` |
| `aliCaptchaV2` | `https://account.djicdn.com/ali_captcha_v2.min.html` in its own window | `captchaVerifyParam`, `scene` |
| `imageCaptcha` | Picture from `/apis/apprest/v1/vcode` | `verificationCode`, `srandom` |

This app only shows the first kind. The page around the frame posts it `{type: "init", cfg: {siteKey}}`, with the key from
`sdkConfig["google.siteKey"]`, and gets `{type: "RESULT", ok, data}` back.

Activation itself only sends the user ID, not the token.

On macOS the settings are in `~/Library/Preferences/com.dji-dji-assistant-2-consumer.Accounts.plist`. `user_id` is hex,
encrypted with AES-256 in ECB mode and a key from Assistant's code. The last block starts with the number of bytes to
drop from the end, itself included. This was checked on one Mac.

### Checked on a Goggles N3

A new N3 with module version 10.00.34.34, older than any version DJI lists, reports protocol 3 and not activated. Its
status reply has the same layout. It pushes the `0x33` request once a second on its own, to type `0x0A` index 0, and
wants no reply. After one `0x35` message with a real user ID it accepted the message, pushed one `0x36` block that
wants no reply, and still reported not activated. Module `0x1C` index 4 answers, the same one Assistant's N3 settings
name.

### Unknown

- What DJI's server checks, and which firmware it accepts
- What the 28 unset bytes in `0x35` are for
- Why `encryption` says AES
- What the two unknown fields in a block hold
- Whether an activation can be undone
- What an O4 Air Unit answers to `0x83`, and which of its modules knows the installed release

## Compared with Assistant

Assistant's side is from its code. On a Goggles 3 only the reading was tried, on an O4 Air Unit Pro the reading
and an update, and on an O4 Air Unit nothing. The O4 column also counts for the Pro.

| Step | Goggles 3 | O4 Air Unit |
|---|---|---|
| USB interface | Matches | Unknown, its product ID was not found. The last row of the USB table is used |
| Firmware version | Matches, `0x1C`:5 | Matches, `0x08`:2 |
| Serial number and activation status | Matches, `0x1C`:4 | Matches, `0x08`:4 |
| Installed release | Matches, `0x0F`:2 | Unknown which module Assistant asks. Without an answer both use `00.00.0000` |
| Activation messages and server request | Matches | Matches |
| Country code after activation | Different, not set, see [Activation](#activation) | Different, not set |
| Restart after activation | Matches, none | Matches, `0x0B` |
| Enter update mode | Matches, mode 4 | Matches, mode 4. Different if that is refused, see [O4 Air Unit](#o4-air-unit) |
| Way to send | Different, never FTP, since its server refuses logins | Matches, except for FTP |
| Packets | Matches for separate files. One tar in packets is refused, since that was not traced | Same |
| Slow packets | Matches | Matches |
| Start, reports and end | Matches | Matches. This app also compares the version if the reports stop |
| Anti-rollback | Different, the level for single countries is not checked | Same |
| Battery limit | Unknown for Assistant. The device refuses the update itself | Same |
