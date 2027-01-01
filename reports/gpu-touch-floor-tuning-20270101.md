# Touch-floor frequency tuning gate

Date 2027-01-01

## Observation

The live 0.1.18 samples show touch and turn-copy work around 1.7 to 2.5 ms. The larger delay is the WindowServer composition and submission queue, which reached 15.8 ms in the tiled-turn negative run. The device log also showed no thermal cap during the captured window.

## Change

`PongAdrenoPlatform.cpp` now accepts the optional `gpu-touch-mhz` boot argument. The default remains `LQ_GPU_INPUT_MHZ`, 710 MHz. A fixed device A/B can request 815 or 900 MHz during the existing touch boost window. The selected value is clamped to the real SM8475 power table and the existing thermal ceiling still applies later in the loop.

This is a feature gate and does not change the shipped default. It avoids forcing a permanent top frequency while making the queue-latency hypothesis directly testable on one image.

## Verification boundary

The host source check passes. No device image has been rebuilt with `gpu-touch-mhz=815` or `gpu-touch-mhz=900` yet. Therefore this change proves configurability and fallback safety, not a frame-rate improvement. The next fixed capture should compare `gpu-touch-mhz` values 710, 815 and 900 with the same scroll, then record late frames, submit-to-start, composition time, GPU level, battery percentage and connector current.
