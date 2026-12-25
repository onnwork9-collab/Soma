"""Check the agent's expression controls with independent data. No GPU is required."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Agent.service import Controller
from Player.Character.Expression import CHANNELS, encode
import soma


def require_error(reply):
    assert not reply['ok'] and reply['error']['code'] == 'invalid_input', reply


def check(out):
    source = out / 'Source'
    source.mkdir()
    sample = source / 'test.f32'
    main = source / 'main.scene'
    raw = 'range 8 16\ntransport 1 1 1 1\nexpression 2 test.f32\n'
    main.write_text(raw)
    data = encode(sample, 9, **{k: np.linspace(0, .35 + .04*i, 9) for i, k in enumerate(CHANNELS)})
    baseline = soma.inspect(main, content=True)['revision']
    encode(sample, 9, jaw=.7)
    assert soma.inspect(main, content=True)['revision'] != baseline
    original = data.tobytes()
    bad = np.ones_like(data)
    bad[2, 0] = np.inf
    malformed = [(raw, original[4:]), (raw, original + b'1234'), (raw, bad.tobytes()),
                 (raw, (data - .1).tobytes()), (raw, (data + .2).tobytes()),
                 (raw.replace('expression 2', 'expression 3'), original),
                 (raw + 'expression 2 test.f32\n', original),
                 (raw + 'field 40 test.f32\n', original),
                 (raw + 'range 8 16\n', original)]
    for scene, payload in malformed:
        main.write_text(scene)
        sample.write_bytes(payload)
        try:
            soma.inspect(main)
        except ValueError:
            continue
        raise AssertionError('Invalid track accepted.')
    main.write_text(raw)
    sample.write_bytes(original)
    with closing(Controller(out)) as engine:
        initial = 'asset_' + 'c'*24
        base, _ = engine.lib.publish(source, initial, {})
        def call(op, name=initial, **kwargs):
            return engine.request(dict(op=op, scene=name, **kwargs))
        def good(op, name=initial, **kwargs):
            reply = call(op, name, **kwargs)
            assert reply['ok'], reply
            return reply

        info = good('inspect', expression_frames=[8, 16])
        assert info['expression']['channels'] == list(CHANNELS)
        assert info['expression']['samples'][1]['chin'] == data[8, -1]
        assert 'test.f32' in base.files
        require_error(call('inspect', expression_frames=[7]))
        edits = dict(press=.25, keyframes=[
            dict(frame=9, lid_l=0, cheek_r=.25),
            dict(frame=11, lid_l=1, press=.75),
            dict(frame=13, lid_l=0, cheek_r=.75),
        ])
        result = good('edit', expression=edits, transport=dict(optics=.625))
        target = engine.lib.get(result['scene'])
        assert result['revision'] != info['revision'] and not result['cached']
        assert good('edit', expression=edits, transport=dict(optics=.625))['cached']
        assert (base.folder/'test.f32').read_bytes() == original
        assert (base.folder/'main.scene').read_text() == raw
        expected = data.copy()
        expected[:, CHANNELS.index('press')] = .25
        expected[3, CHANNELS.index('press')] = .75
        expected[1:6, CHANNELS.index('lid_l')] = [0, .5, 1, .5, 0]
        expected[1:6, CHANNELS.index('cheek_r')] = np.linspace(.25, .75, 5)
        assert (target.folder/'test.f32').read_bytes() == expected.tobytes()
        readback = good('inspect', result['scene'], expression_frames=[10, 11])
        assert readback['expression']['samples'][0]['lid_l'] == .5
        assert readback['history']['expression'] == edits and readback['transport']['optics'] == .625
        inherited = good('edit', result['scene'], expression={'jaw': 0})
        expected[:, CHANNELS.index('jaw')] = 0
        assert (engine.lib.get(inherited['scene']).folder/'test.f32').read_bytes() == expected.tobytes()
        alone = good('edit', expression={'chin': .75})
        isolated = engine.lib.get(alone['scene'])
        assert [k for k in base.files if base.files[k] != isolated.files[k]] == ['test.f32']
        assert isolated.revision != base.revision
        invalid = [{}, {'lid_l': True}, {'lid_l': -1}, {'purse': 1.01}, {'lid_l': float('nan')},
                   {'unknown': .5}, {'keyframes': []}, {'keyframes': [{'frame': 9}]},
                   {'keyframes': [{'frame': 8, 'bad': 0}]}, {'keyframes': [{'frame': 7, 'jaw': 1}]},
                   {'keyframes': [{'frame': 17, 'jaw': 1}]}, {'keyframes': [{'frame': 9.2, 'jaw': 1}]},
                   {'keyframes': [dict(frame=8, jaw=1)]*2},
                   {'keyframes': [dict(frame=10, jaw=1), dict(frame=9, jaw=1)]}]
        before = engine.lib.names()
        for edit in invalid:
            require_error(call('edit', expression=edit))
        assert engine.lib.names() == before
        conflict = call('edit', expression={'jaw': .5}, if_revision='f'*64)
        assert conflict['error']['code'] == 'revision_conflict'
        source.mkdir()
        main.write_text('range 8 16\n')
        other, _ = engine.lib.publish(source, 'asset_' + 'b'*24, {})
        assert good('inspect', other.name)['expression'] is None
        require_error(call('edit', other.name, expression={'jaw': .25}))
        assert (base.folder/'test.f32').read_bytes() == original

    return dict(channels=len(CHANNELS), invalid_tracks_rejected=len(malformed),
                invalid_edits_rejected=len(invalid), nonzero_start=True, parent_unchanged=True,
                exact_channel_checks=True, cached_replay=True, revision_conflict_rejected=True,
                missing_track_rejected=True, includes_gpu=False)


if __name__ == '__main__':
    (ROOT/'Scratch').mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT/'Scratch') as tmp:
        print(json.dumps(check(Path(tmp)), indent=2))

