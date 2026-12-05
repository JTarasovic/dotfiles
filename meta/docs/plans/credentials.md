# Credentials: replace LastPass with sops + hardware-backed age

Status: **parked 2026-12-05**, waiting on a new YubiKey (the old one is a NEO, which `age-plugin-yubikey` doesn't support).

## Why

- LastPass (`lpass`) forced a password reset after every long gap between logins, so it was effectively unusable. Its secrets also ended up as plaintext in `~/.config/chezmoi/chezmoi.toml` and in rendered dotfiles.
- An Infomaniak admin API token (for mail filter rules) is coming after the Runbox move, and it needs somewhere to live.
- Agents run as you. They read env vars, dotfiles and anything else that decrypts without a human step. The goal is a store that is at least resistant to that.

## Threat model in one paragraph

Anything that decrypts without a human step can be decrypted by any process running as you, an agent included. So there are three things to stack:
1. **The key can't leave the machine.** It lives in hardware: the YubiKey or the TPM. The identity files on disk are just handles to it.
2. **The key can't be used without a human.** A YubiKey touch on every decrypt, or a TPM PIN as the fallback.
3. **Plaintext only goes where it's needed.** It's handed to one child process (`with-secret`), never exported in a shell or rendered into a file.

Secrets that daemons read unattended (mbsync, aerc, waybar weather) sit in the Secret Service. Once it's unlocked, any process running as you can read them. For those, the defence is confining the agent (step 5), not choosing a better store.

## Design

| Recipient | Role | Guard |
|---|---|---|
| YubiKey 5 #1 (`age-plugin-yubikey`, PIV) | daily driver | PIN once per session, touch on every decrypt (`--touch-policy always`, or `cached` for 15 s) |
| YubiKey 5 #2 | spare, stored somewhere else | same |
| TPM (`age-plugin-tpm --pin`) | this machine when no YubiKey is plugged in | TPM PIN |
| Offline age key | disaster recovery | printed or stored in a password manager, never on disk |

- **Store.** A private git repo cloned to `~/.local/share/secrets`, containing `.sops.yaml` and `personal.yaml`. It is not a submodule. chezmoi clones it with a `git-repo` entry in `.chezmoiexternal.toml`, and only `run_` scripts and runtime wrappers read it, by path.
- **`personal.yaml` layout:**
  ```yaml
  keyring:            # seeded into the Secret Service by run_onchange_after_secrets-seed
    - label: OpenWeatherMap API key
      attributes: {service: openweathermap}
      secret: ...
    - label: aerc <account>
      attributes: {service: aerc, account: <account>}
      secret: ...
  env:                # handed out per process by with-secret
    INFOMANIAK_TOKEN: ...
  ```
- **Server secrets** stay in `~/Development/nixconfig/secrets/`. Add the new recipients to that repo's `.sops.yaml`. The server recipients don't change, so deploys aren't affected.

## Done

- [x] Removed LastPass and the reddit feed secret from `.chezmoi.toml.tmpl`. The reddit feed is dropped entirely.
- [x] The waybar weather key is no longer rendered into the config. `scripts/weather` reads it from the keyring at runtime (`secret-tool lookup service openweathermap`) and keeps it out of argv. The key was moved into the keyring by hand, and `chezmoi init` and `chezmoi apply` have been run.
- [x] Added `.chezmoiscripts/linux/run_onchange_after_secrets-seed.sh.tmpl`. It decrypts once and runs `secret-tool store` for each `keyring` entry. It renders empty until `personal.yaml` exists, and was tested against stub `sops` and `secret-tool`.
- [x] Added `private_dot_local/bin/executable_with-secret`. Usage: `with-secret VAR[,VAR] -- cmd`. Tested against a stub `sops`.
- [x] `chmod 600 ~/.config/sops/age/keys.txt` (it was 644).
- [x] Installed `sops`, `age-plugin-tpm`, `age-plugin-yubikey`, `tpm2-tools`, `pcsclite` and `ccid`, and enabled `pcscd.socket`.
- [x] TPM access: `jason` is in `tss`, plus an ACL on `/dev/tpmrm0` for the current boot so no logout was needed.
- [x] Tried `age-plugin-yubikey` with the old YubiKey NEO: it's unsupported. The failed attempt left an empty `~/.config/sops/age/yubikey.txt`, which can be deleted.

## To do

1. **Hardware identities**
   - [ ] Buy two YubiKey 5 series keys (see "Key choice" below).
   - [ ] Sticker the keys: **blue = primary** (carried), **red = backup** (stored somewhere else; "break glass"). Write each serial (`ykman list --serials`) and its colour next to its recipient in `.sops.yaml`, e.g. `&yk_blue  # 5C NFC, serial 12345678`.
   - [ ] On each YubiKey, run `age-plugin-yubikey --generate --touch-policy always --pin-policy once`. Each prints a recipient (`age1yubikey1…`) and an identity stub.
   - [ ] `age-plugin-tpm --generate --pin -o ~/.config/sops/age/tpm.txt`
   - [ ] Run `age-keygen` for the offline backup key. Save its output on paper or in a password manager, never on disk, and record its recipient.
2. **nixconfig**
   - [ ] Add the four recipients to `.sops.yaml` alongside `*jason` in every `age:` group.
   - [ ] `for f in secrets/*.yaml; do sops updatekeys -y "$f"; done`. This runs once per file, not once per key, and still decrypts with the software key.
   - [ ] Switch `~/.config/sops/age/keys.txt` to the hardware identity stubs, YubiKeys first, then TPM. Keep the software key as `software.txt.bak` until the next item is checked.
   - [ ] Check that `sops -d secrets/omada.yaml` asks for a touch, and asks for the TPM PIN when no YubiKey is plugged in. Also check that sops passes the plugin prompts through, and that a missing YubiKey falls through to the TPM instead of blocking.
   - [ ] Remove `*jason` from `.sops.yaml`, run `updatekeys` again, and delete the software key.
3. **Personal store**
   - [ ] Create the private repo, clone it to `~/.local/share/secrets`, and add `.sops.yaml` (the same four recipients) and `personal.yaml` (OpenWeatherMap, both aerc accounts).
   - [ ] Add the `git-repo` entry to `.chezmoiexternal.toml`, then `chezmoi apply`. The seed script runs on the apply after the clone exists.
4. **Agent-adjacent env**
   - [ ] Find which API tokens get exported into agent environments. Drop the ones that aren't needed and move the rest behind `with-secret`.
   - [ ] The Infomaniak token goes in the `env` map, and the filter tooling in `meta/mail/` runs through `with-secret`.
5. **Confine agents**
   - [ ] Turn on the Claude Code sandbox in user settings (machine-local, not the managed template). Deny reads of `~/.config/sops/**`, `~/.config/chezmoi/chezmoi.toml`, `~/.local/share/keyrings/**`, `~/.local/share/secrets/**` and `/dev/tpmrm0`, and block the session-bus socket.
   - [ ] Check that `secret-tool lookup …` and `sops -d …` both fail from a sandboxed Bash call.

## Key choice

- **What's needed.**
  - PIV, for `age-plugin-yubikey`.
  - OATH, for `rofi-otp`.
  - FIDO2, for web logins.
  
  Only the **YubiKey 5 series** has all three. The blue Security Key series and the YubiKey Bio are FIDO-only.
- **Buy two.** PIV and OATH keys can't be copied off a YubiKey, so the spare has to be enrolled as its own recipient, registered for its own FIDO2 logins, and given its own OATH accounts.
- **Firmware.** It can't be upgraded, so buy new from Yubico or an authorized reseller to get current firmware (5.7 or later).
- **Pick: two YubiKey 5C NFC.**
  - USB-C fits current machines, and the plugs are sturdier than the NEO's.
  - NFC lets either key work with a phone (FIDO2 logins, OATH codes via Yubico Authenticator).
  - Two identical keys means either one can be the daily key.
- **Alternatives:**
  - 5C Nano as a key that lives in the desktop's port: nothing to plug in, and the touch policy still needs a human for every decrypt. It has no NFC and is easy to forget it's there.
  - YubiKey 5 NFC (USB-A) if the desktop has no USB-C port within reach.

## Fallback if YubiKeys are out

Solo v2 keys work through `age-plugin-fido2-hmac` (AUR), using FIDO2 hmac-secret with a separate identity, so the recipient is a plain `age1…` key. The plugin is pre-1.0, and during a decrypt the derived key is held briefly in memory.
