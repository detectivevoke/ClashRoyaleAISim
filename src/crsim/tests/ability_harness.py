"""A test-local Battle with the ability-core hooks installed.

Battle.py is not edited here. The subclass and the
damage-entry patch below are exactly what the hook diff adds to the real Battle:
  * Battle.__init__ builds ``self.abilities = AbilitySystem(self)``;
  * Battle.step runs ``self.abilities.tick()`` right after the step's
    ``_rebuild_index()`` (which follows ``_tick_zones()``);
  * Battle.activate_ability asks the system first and keeps the legacy path for
    units the system does not handle;
  * UnitDamageQueries.modify_damage reads abilities.modify_damage.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import abilities
from crsim import battle as battle_module
from crsim.battle import Battle


# Once the hook has landed, Battle builds its own AbilitySystem and the harness
# steps aside, so the same tests run against the real Battle.
NATIVE = hasattr(Battle(), "abilities")


class AbilityBattle(Battle):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not NATIVE:
            self.abilities = abilities.AbilitySystem(self)

    def _tick_zones(self):
        # The hook runs after the step's index rebuild; the step rebuilds the
        # index right after _tick_zones, so the harness rebuilds it here first.
        super()._tick_zones()
        if not NATIVE:
            self._rebuild_index()
            self.abilities.tick()

    def activate_ability(self, unit_id):
        if not NATIVE:
            handled = self.abilities.activate(unit_id)
            if handled is not None:
                return handled
        return super().activate_ability(unit_id)


_ORIGINAL_MODIFY = battle_module.UnitDamageQueries.modify_damage


def _modify_damage(self, damage):
    return abilities.modify_damage(self.target_unit, damage)


def install_damage_hook():
    if not NATIVE:
        battle_module.UnitDamageQueries.modify_damage = _modify_damage


def remove_damage_hook():
    battle_module.UnitDamageQueries.modify_damage = _ORIGINAL_MODIFY


def spawned(battle, side, card, x, y, deploy_ms=0, **kwargs):
    """Makes one card's bodies now; returns the last body of that card's row."""
    before = len(battle.units)
    battle._spawn(side, card, x, y, deploy_ms=deploy_ms, **kwargs)
    return battle.units[-1] if len(battle.units) > before else None


def run(battle, ticks):
    for _ in range(ticks):
        battle.step()


def set_elixir(battle, side, whole):
    battle.sides[side].elixir = whole * abilities.SCALE
