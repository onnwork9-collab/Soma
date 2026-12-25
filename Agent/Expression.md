# Direct a face with 16 expression channels

Use a scene that binds a face to the expression buffer. Aurora has no face. Replace the sample scene ID and frame numbers with values for your own rig.

## Inspect and edit

Use `inspect` to check for an expression track. The optional field `expression_frames` accepts a list of 1 to 24 frame numbers. The response gives the weights for each requested frame. A scene without a track returns `expression: null` when no frames are requested.

Use values from 0 to 1. A weight of 0 releases the control. A weight of 1 applies the full action. The suffix `_l` selects negative X on the head. The suffix `_r` selects positive X. The camera can change which side you see.

| Channels | Action |
|---|---|
| `brow_inner_l`, `brow_inner_r` | Lift the inner brow. |
| `brow_outer_l`, `brow_outer_r` | Lift the outer brow. |
| `lid_l`, `lid_r` | Close the eyelid. A value of 1 closes the eye. |
| `cheek_l`, `cheek_r` | Raise the cheek. |
| `corner_l`, `corner_r` | Lift the corner of the mouth. |
| `sneer_l`, `sneer_r` | Raise the upper lip beside the nose. |
| `jaw`, `purse`, `press`, `chin` | Open the jaw, round the lips, press the lips together or raise the chin. |

Supply an `expression` object in an `edit` request. This example raises one corner of the mouth between frames 280 and 296.

```json
{"op":"edit","scene":"MyCharacter","expression":{"press":0.05,"keyframes":[
  {"frame":280,"corner_r":0.12},
  {"frame":288,"corner_r":0.64},
  {"frame":296,"corner_r":0.16}
]}}
```

A flat value sets a channel for the full take. Keyframes override that value between the first and last keys for that channel. Without a flat value, the original animation remains outside this interval. A single key affects one frame. The agent uses linear interpolation for each channel separately. Supply up to 512 keys in increasing frame order. Use the original weights at the ends of the interval to avoid a sudden change.

To edit a specific revision, supply `if_revision` from the last inspection. The agent copies the scene and replaces only the selected weights. No new shader compilation is necessary. Other scenes need the native `expression 2` declaration and a shader that uses these weights.

## Test the editor

Run `.\.venv\Scripts\python.exe -B Tests\expression_agent.py`. The test uses an independent nine-frame track and checks the saved data. Run `.\.venv\Scripts\python.exe -B Tests\expression_native.py` to read all channels from the native shaders.

