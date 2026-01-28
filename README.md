# Subnetting KRunner Runner

KRunner D-Bus runner that calculates IPv4 subnet details from an IP address and mask.

## Requirements

- KDE Plasma 6 / KRunner
- Python 3 with D-Bus + GObject Introspection modules (dbus, gi)

## Install dependencies

### Arch Linux

```bash
sudo pacman -S --needed python python-dbus python-gobject
```

### Debian

```bash
sudo apt install python3 python3-dbus python3-gi
```

### Ubuntu

```bash
sudo apt install python3 python3-dbus python3-gi
```

Optional clipboard helpers (for copy actions): `wl-clipboard` (Wayland) or `xclip`/`xsel` (X11).

## Install

```bash
./install.sh
```

Restart KRunner after install (the script prints the right command for your system).

## Usage

Type the keyword (default: `subnet`) followed by an IPv4 address:

- `subnet 192.168.1.10/24`
- `subnet 192.168.1.10 255.255.255.0`
- `subnet 192.168.1.10 24`

Select a result to copy its value to the clipboard.

## Configure keyword

Edit `~/.config/krunner-subnetting.ini`:

```ini
[subnetting]
keyword = subnet
```

Then restart KRunner to reload the config.

You can also set Trigger Words in KRunner settings. For a dedicated Configure
button, install the KCM in `./kcm` by running `./kcm/install.sh`.

Override via environment:

```bash
KRUNNER_SUBNETTING_KEYWORD=mask
```

## Troubleshooting

- If the runner does not appear, restart KRunner and ensure the runner is enabled.
- If you see import errors for dbus/gi, install Python D-Bus and GObject packages
  (often `python3-dbus` and `python3-gi` / `pygobject`).
- If clipboard actions do not copy, install `wl-clipboard` (Wayland) or `xclip`/`xsel` (X11).

## Uninstall

```bash
./uninstall.sh
```
