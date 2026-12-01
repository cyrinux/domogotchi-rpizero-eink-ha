# Third-party licenses and attributions

Domogotchi's original application code, documentation, bitmap font and character
art are MIT licensed (see [LICENSE](LICENSE)). The project depends on and vendors
the following components. Their licenses remain in force.

## Vendored Waveshare e-Paper drivers

Directory: `src/domogotchi/hardware/waveshare_epd/`

Files `epdconfig.py`, `epd2in13_V2.py`, `epd2in13_V3.py` and
`epd2in13_V4.py` are derived from the official Waveshare e-Paper repository:

- Upstream: <https://github.com/waveshareteam/e-Paper>
- Copyright: Waveshare team
- License: MIT (permission notice included in each driver source file)

Domogotchi modifications to `epdconfig.py`: lazy hardware import, configurable
SPI bus/device, and no hardware initialization at import time. Driver logic is
otherwise kept close to upstream.

The MIT permission notice from the upstream files is reproduced here:

> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

## Runtime dependencies

| Component | Version range | License | Project |
| --- | --- | --- | --- |
| Pillow | `>=10.4,<12` | MIT-CMU (HPND-style) | <https://python-pillow.org/> |
| paho-mqtt | `>=2.0,<3` | EPL-2.0 OR BSD-3-Clause | <https://eclipse.org/paho/> |
| PyYAML | `>=6.0,<7` | MIT | <https://pyyaml.org/> |
| spidev (optional) | `>=3.5` | MIT | <https://github.com/doceme/py-spidev> |
| gpiozero (optional) | `>=2.0` | BSD-3-Clause | <https://gpiozero.readthedocs.io/> |
| smbus2 (optional) | `>=0.4` | MIT | <https://github.com/kplindegaard/smbus2> |
| RPi.GPIO (optional, installer) | Debian package | MIT | <https://pypi.org/project/RPi.GPIO/> |

Optional Debian packages (`python3-pil`, `python3-yaml`, `python3-spidev`,
`python3-gpiozero`, `python3-rpi.gpio`, `python3-paho-mqtt`) carry the same
licenses as their upstream projects.

## Fonts and artwork

The 5×7 bitmap font and all built-in character/prop art are original works
created for Domogotchi and are MIT licensed with the application. Character
preview PNGs under `assets/characters/` are generated from that original art.
The example custom pack under `characters/pixel-blob/` is also original.

## Home Assistant examples

The example package and blueprints are original YAML written for this project
and MIT licensed. Home Assistant itself is a separate project under the Apache
License 2.0; Domogotchi is not affiliated with Home Assistant.

## Pwnagotchi inspiration

Domogotchi is inspired by Pwnagotchi and Tamagotchi. No Pwnagotchi source code or
assets are included. Pwnagotchi is a separate project with its own license;
Domogotchi does not require it, its operating system, Bettercap or monitor mode.

## Trademarks

Raspberry Pi, Home Assistant, Waveshare, Pwnagotchi and Tamagotchi are trademarks
of their respective owners. This independent project is not endorsed by them.
