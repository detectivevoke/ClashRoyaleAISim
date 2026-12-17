"""Training stack over ``crsim.env``.

- ``crsim.rl.obs``      packs the env's dict observation into three fixed arrays
                        (floats, card ids, action mask) and adapts a live
                        ``Bridge`` (the vision fold's cursor) to the same arrays.
- ``crsim.rl.vec_env``  ``SubprocVecEnv`` / ``SyncVecEnv``: N envs, deterministic
                        seeding, auto-reset, worker-side or external opponents.
- ``crsim.rl.bench``    throughput report (env steps/s at N workers).
- ``crsim.rl.bots``     rule-based opponent ladder (defender, beatdown, chip,
                        mixed) for evaluation and the training mix; the league
                        is ``tools/bot_league.py``.
- ``crsim.rl.policy``   the torch policy (needs torch).
- ``crsim.rl.ppo``      self-play PPO with an opponent pool (needs torch).

The env side (``obs``, ``vec_env``, ``bench``) needs only numpy, so the workers
run on the plain engine Python too; ``policy``/``ppo`` need torch.
"""
