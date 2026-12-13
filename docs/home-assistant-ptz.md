# Home Assistant PTZ gestures

The bridge accepts movement and stop requests independently of the video player.
This documents the API contract, not a claim of hardware testing on every camera.

Community example by volodinind-cell:
https://gist.github.com/volodinind-cell/447c518f7c056a9dc8a6d96443320d68

That author reports working hold/release and swipe controls on two cameras using
Advanced Camera Card. See upstream issue #7 for the original request.

## API

POST JSON to `http://BRIDGE_HOST:8787/api/ptz/move`:

```json
{"deviceId":"YOUR_DEVICE_ID","direction":"left"}
```

Use `up`, `down`, `left`, `right`, or `stop`. Read the HTTP response: successful
submission alone is not confirmation that the physical camera moved or stopped.
Keep this control endpoint on a trusted network; do not expose it publicly.

## Home Assistant wiring

```yaml
rest_command:
  bridge_camera_ptz:
    url: "http://BRIDGE_HOST:8787/api/ptz/move"
    method: POST
    content_type: application/json
    payload: '{{ {"deviceId": device_id, "direction": direction} | to_json }}'
    timeout: 5
```

Use Advanced Camera Card's `data_start_left/right/up/down` actions to dispatch
movement, and its matching `data_end_*` actions to dispatch `stop`. The linked
community example supplies the scripts and card configuration. Verify them
against your installed card version and actual script entity IDs.

Test Stop before enabling gestures. Movement can continue if the browser closes
or the network loses the release command. Keep a manual Stop available, and use
a bounded safety-stop automation where continuous movement is unsafe. Do not
assume cancelling a Home Assistant script stops the camera motor.
