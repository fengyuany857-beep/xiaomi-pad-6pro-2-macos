# ShengHidInput

XNU `IOHIDDevice` input driver for `sheng` touch and physical buttons.

- Exposes multitouch panels and a dedicated Consumer Control (`0x0C/0x01`) service for instant single-press power and volume lock/wake.

Touch diagnostics include `[touch hid latency]`, which measures the time from the latest coherent `TouchProbe` publication to a successful HID submit. The counters are `reports`, `last_us`, `max_us`, and submissions over 8.333 ms. This is a kernel pipeline metric and does not measure optical scanout latency.

Build and interface details: [documentation](https://unixnu.com/drivers/sheng-hid-input). Component sources and dependencies: [catalog](https://unixnu.com/reference/components).
