import { describe, expect, it } from "vitest";

import lifecycle from "../../../lifecycle/transitions.json";
import financeParity from "../data/finance-parity.json";

import { allocate, baseline, estimate, plans, scenario } from "./finance";
import type { State } from "./replay";
import { getSnapshot, initialReplay, readSpans, replays, transition } from "./replay";

describe("local financial parity with the Python scenarios", () => {
  it("matches the Python matrix for scenario totals", () => {
    for (const row of financeParity.estimates) {
      const plan = plans.find(entry => entry.plan_id === row.plan)!;
      const input = row.assumptions === "reference" ? baseline : scenario;
      expect(estimate(input, plan, row.deductible, row.capacity)).toEqual(row.expected);
    }
  });

  it("matches the Python matrix for bounded exact-cent allocations", () => {
    for (const row of financeParity.allocations) {
      const plan = plans.find(entry => entry.plan_id === row.plan)!;
      expect(allocate(row.allowed, plan, row.deductible, row.capacity)).toEqual(row.expected);
    }
  });
});

describe("curated synthetic replays", () => {
  it("uses the same transition table and preserves approval order", () => {
    const initial = initialReplay(replays[0]!);
    expect(transition(initial, "start_submission")).toBe(initial);
    const draft = transition(initial, "review_evidence", "prepare_draft");
    expect(draft.state).toBe("READY_FOR_APPROVAL");
    expect(transition(draft, "start_submission")).toBe(draft);
    const approved = transition(draft, "approve", "start_submission", "record_submission", "payer_approve");
    expect(approved.state).toBe("PAYER_APPROVED");
  });

  it("matches every canonical ordinary edge", () => {
    const replay = initialReplay(replays[0]!);
    for (const [state, edges] of Object.entries(lifecycle.states)) {
      const initial = { ...replay, state: state as State };
      for (const [event, edge] of Object.entries(edges)) {
        expect(transition(initial, event).state).toBe(edge.target);
      }
      expect(transition(initial, "unsupported_event")).toBe(initial);
    }
  });

  it("preserves Python-computed requirement counts and exact evidence spans", () => {
    for (const replay of replays) {
      for (const snapshot of [replay.baseline, replay.revised, replay.resubmission]) {
        if (!snapshot) continue;
        expect(snapshot.total).toBe(snapshot.requirements.length);
        expect(snapshot.met).toBe(snapshot.requirements.filter(rule => rule.status === "met").length);
        for (const document of snapshot.documents) {
          for (const fact of document.facts) {
            expect(readSpans(document.text, fact)[1]).toBe(fact.quote);
          }
        }
      }
    }
  });

  it("keeps the original note and the separately attached diary", () => {
    const replay = replays.find((entry) => entry.variant === "ambiguous")!;
    const initial = initialReplay(replay);
    expect(getSnapshot(replay, initial)?.route).toBe("evidence_review");
    const reviewed = getSnapshot(replay, { ...initial, attached: true });
    expect(reviewed?.route).toBe("ready");
    expect(reviewed?.documents.length).toBe(2);
    const document = reviewed?.documents[1]!;
    const fact = document.facts[0]!;
    expect(readSpans(document.text, fact)[1]).toContain("88%");
  });
});
