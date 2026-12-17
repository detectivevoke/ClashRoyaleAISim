/*
 * Differential-oracle driver for crforge (https://github.com/voonhous/crforge, Apache-2.0).
 *
 * Built against crforge @ 1f4243c4aec474199ba83edc329b651686c350c6: the conformance module's
 * ReplaySmokeRun / SmokeObserver, run in batch so the game tables are loaded once. It is compiled
 * into runs/ by tools/crforge_oracle.py (never committed as a class file) and lives in the
 * org.crforge.conformance package only to reach SmokeObserver.stopped, which is package-private.
 *
 * Protocol: args "--tables DIR". Reads jobs from stdin, one JSON object a line:
 *   {"scenario": FILE, "out": FILE, "ticks": N, "shape": "replay"|"generated"}
 * Steps the battle exactly as ReplaySmokeRun.simulate does under the terminal-aware schema (V2:
 * until the battle's own stop predicate or the horizon), writes one observation a line to "out"
 * (SmokeObserver's fields plus "z" and "hz" on characters and projectiles, read from the same
 * objects in the same order) and answers one JSON status line per job on the real stdout:
 *   {"job": i, "status": "completed"|"unsupported"|"invalid", "plays": [...], "error": "..."}
 * Anything the battle core prints itself is discarded so the protocol stays clean.
 */
package org.crforge.conformance;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.crforge.core.battle.BattleEntity;
import org.crforge.core.battle.data.GameTables;
import org.crforge.core.battle.projectile.ProjectileEntity;
import org.crforge.core.battle.replay.ReplayBattle;
import org.crforge.core.battle.replay.ReplayScenario;
import org.crforge.core.battle.replay.ScenarioPlan;
import org.crforge.core.battle.replay.ScenarioShape;
import org.crforge.core.battle.replay.UnsupportedScenarioException;
import org.crforge.core.battle.unit.Standard1v1Battle;
import org.crforge.core.battle.unit.WorldEntity;

public final class OracleDriver {

  private static final ObjectMapper MAPPER = new ObjectMapper();

  private OracleDriver() {}

  public static void main(String[] args) throws Exception {
    String tablesDir = null;
    for (int i = 0; i + 1 < args.length; i += 2) {
      if (args[i].equals("--tables")) {
        tablesDir = args[i + 1];
      }
    }
    if (tablesDir == null) {
      throw new IllegalArgumentException("missing --tables");
    }
    PrintStream protocol = new PrintStream(System.out, true, StandardCharsets.UTF_8);
    // The battle core's own debug prints (if any) must not reach the protocol stream.
    System.setOut(new PrintStream(OutputStream.nullOutputStream()));
    GameTables tables = GameTables.load(Paths.get(tablesDir));
    protocol.println(
        "{\"ready\":true,\"version\":\""
            + tables.version()
            + "\",\"content_sha\":\""
            + tables.contentSha()
            + "\"}");
    BufferedReader in =
        new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
    String line;
    int job = 0;
    while ((line = in.readLine()) != null) {
      if (line.isBlank()) {
        continue;
      }
      Map<String, Object> result = new LinkedHashMap<>();
      result.put("job", job++);
      try {
        JsonNode spec = MAPPER.readTree(line);
        runJob(spec, tables, result);
      } catch (UnsupportedScenarioException e) {
        result.put("status", "unsupported");
        result.put("error", e.feature() + " / " + e.input());
      } catch (UnsupportedOperationException e) {
        result.put("status", "unsupported");
        result.put("error", String.valueOf(e.getMessage()) + " @ " + where(e));
      } catch (Throwable e) {
        result.put("status", "invalid");
        result.put("error", e.toString() + " @ " + where(e));
      }
      protocol.println(MAPPER.writeValueAsString(result));
    }
  }

  private static String where(Throwable e) {
    StackTraceElement[] st = e.getStackTrace();
    StringBuilder sb = new StringBuilder();
    for (int i = 0; i < Math.min(4, st.length); i++) {
      sb.append(st[i].getClassName().replace("org.crforge.core.", ""))
          .append('.')
          .append(st[i].getMethodName())
          .append(':')
          .append(st[i].getLineNumber())
          .append(' ');
    }
    return sb.toString().trim();
  }

  private static void runJob(JsonNode spec, GameTables tables, Map<String, Object> result)
      throws Exception {
    byte[] bytes = Files.readAllBytes(Paths.get(spec.path("scenario").asText()));
    int ticks = spec.path("ticks").asInt();
    ScenarioShape shape = ScenarioShape.of(spec.path("shape").asText("replay"));
    JsonNode scenario = MAPPER.readTree(bytes);
    ScenarioPlan plan = new ReplayScenario(tables, shape).translate(scenario);
    Standard1v1Battle battle = ReplayBattle.build(tables, plan);
    try (BufferedWriter out =
        Files.newBufferedWriter(Paths.get(spec.path("out").asText()), StandardCharsets.UTF_8)) {
      write(out, battle);
      int executed = 0;
      int checked = 0;
      String failure = null;
      while (executed < ticks && !SmokeObserver.stopped(battle)) {
        try {
          battle.getBattle().step();
        } catch (UnsupportedOperationException e) {
          failure = "unsupported at tick " + (executed + 1) + ": " + e.getMessage() + " @ " + where(e);
          break;
        }
        executed++;
        checked = ReplayBattle.checkItems(battle, plan, checked);
        write(out, battle);
      }
      result.put("executed_ticks", executed);
      result.put("stopped", SmokeObserver.stopped(battle));
      if (failure != null) {
        result.put("status", "unsupported");
        result.put("error", failure);
      } else {
        result.put("status", "completed");
      }
    }
    List<Map<String, Object>> plays = new ArrayList<>();
    for (Standard1v1Battle.Play play : battle.getPlays()) {
      Map<String, Object> entry = new LinkedHashMap<>();
      entry.put("name", play.name());
      entry.put("tick", play.tick());
      entry.put("match_code", play.matchCode());
      entry.put("placed", play.result() != null && play.result().placed());
      entry.put("units", play.units().size());
      if (play.result() != null) {
        // Where the card was actually put down (PlacementSearch's snap / relocation).
        entry.put("x", play.result().x());
        entry.put("y", play.result().y());
      }
      plays.add(entry);
    }
    result.put("plays", plays);
  }

  private static void write(BufferedWriter out, Standard1v1Battle battle) throws Exception {
    ObjectNode observation = (ObjectNode) SmokeObserver.observe(battle, SmokeSchema.V2);
    ArrayNode entities = (ArrayNode) observation.get("entities");
    int i = 0;
    for (BattleEntity entity : battle.getBattle().getHolder().entities()) {
      ObjectNode item = (ObjectNode) entities.get(i++);
      if (entity instanceof WorldEntity world && entity.getKind() == BattleEntity.KIND_CHARACTER) {
        item.put("z", world.getView().getZ());
        item.put("hz", world.getView().getHeightOffset());
      } else if (entity instanceof ProjectileEntity projectile) {
        item.put("z", projectile.getZ());
        item.put("kind", "projectile");
      } else {
        item.put("kind", entity.getClass().getSimpleName());
      }
    }
    out.write(MAPPER.writeValueAsString(observation));
    out.write('\n');
  }
}
