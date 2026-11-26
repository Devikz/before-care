import lifecycle from "../../../lifecycle/transitions.json";
import replayFile from "../data/replays.json";

export type State = keyof typeof lifecycle.states | "MANUAL_REVIEW" | "FAILED_SAFE";
export type EvidenceStatus =
  | "met" | "not_met" | "ambiguous" | "conflicting"
  | "not_documented" | "not_documented_unverified";

export interface Proof {
  id: string;
  key: string;
  quote: string;
  start: number;
  end: number;
}
export interface Document {
  documentId: string;
  version: number;
  text: string;
  recorded: string;
  authorRole: string;
  facts: Proof[];
}
export interface Requirement {
  id: string;
  label: string;
  status: EvidenceStatus;
  evidenceIds: string[];
  manual: boolean;
}
export interface Snapshot {
  route: "ready" | "evidence_review" | "manual_review";
  met: number;
  total: number;
  basisPoints: number | null;
  documents: Document[];
  requirements: Requirement[];
}
export interface Replay {
  id: string;
  title: string;
  procedure: string;
  site: string;
  urgency: "routine" | "expedited" | "urgent";
  variant: "ambiguous" | "ready" | "manual" | "claim" | "gap" | "authorized";
  focus: string;
  intendedDate: string;
  plan: string;
  policy: string | null;
  policySource?: number;
  baseline: Snapshot | null;
  revised?: Snapshot | null;
  status: State;
  payloadHash?: string;
  revisedPayloadHash?: string;
  firstOutcome?: "pended" | "denied";
  resubmission?: Snapshot;
  respondBy?: string | null;
  manualReason?: string;
  initialAppointment?: string | null;
  unitsPerformed: number;
  authorization?: {
    authorization_id: string;
    valid_from: string;
    valid_through: string;
  };
}
export interface ReplayState {
  state: State;
  attached: boolean;
  draftVersion: 1 | 2;
  seen: string[];
  clinicianConfirmed: boolean;
  eventHistory: string[];
  billedUnits: number;
  appointmentDay: string | null;
}
type Edge = { target: State };
const table = lifecycle.states as Record<string, Record<string, Edge>>;

export const replays = replayFile.cases as Replay[];

export function initialReplay(replay: Replay): ReplayState {
  return {
    state: replay.status,
    attached: false,
    draftVersion: 1,
    seen: [],
    clinicianConfirmed: replay.status !== "REQUIREMENTS_RESOLVED" && replay.status !== "MANUAL_REVIEW",
    eventHistory: [],
    billedUnits: replay.variant === "claim" ? replay.unitsPerformed + 1 : replay.unitsPerformed,
    appointmentDay: null,
  };
}

export function transition(state: ReplayState, ...actions: string[]): ReplayState {
  let current = state.state;
  for (const action of actions) {
    const edge = table[current]?.[action];
    if (!edge) return state;
    current = edge.target;
  }
  return { ...state, state: current, eventHistory: [...state.eventHistory, ...actions] };
}

export function getSnapshot(replay: Replay, state: ReplayState): Snapshot | null {
  if (state.draftVersion === 2 && replay.resubmission) return replay.resubmission;
  return (state.attached ? replay.revised : replay.baseline) ?? replay.baseline;
}

export function readSpans(text: string, proof: Proof): [string, string, string] {
  const points = Array.from(text);
  return [
    points.slice(0, proof.start).join(""),
    points.slice(proof.start, proof.end).join(""),
    points.slice(proof.end).join(""),
  ];
}

export const evidenceLabels: Record<EvidenceStatus, string> = {
  met: "Documented", not_met: "Criterion unmet", ambiguous: "Ambiguous",
  conflicting: "Conflicting", not_documented: "Not documented",
  not_documented_unverified: "Unverified",
};

export function rowState(replay: Replay, state: ReplayState): string {
  switch (state.state) {
    case "MANUAL_REVIEW": return "Manual review";
    case "SERVICE_PERFORMED": return "Reconciliation";
    case "CLAIM_READY": return "Claim ready";
    case "CLAIM_SUBMITTED": return "Claim submitted";
    case "ADJUDICATED": return "Adjudicated";
    case "PENDED": return "Information requested";
    case "DENIED": return "Denied";
    case "DENIED_FINAL": return "Denial upheld";
    case "RECONSIDERATION_REQUESTED": return "Reconsideration requested";
    case "PAYER_APPROVED": return "Authorized";
    case "HUMAN_APPROVED": return "Reviewer approved";
    case "READY_FOR_APPROVAL": return "Awaiting approval";
    case "SCHEDULED": return "Scheduled";
    default:
      return getSnapshot(replay, state)?.route === "ready" ? "Ready for review" : "Evidence review";
  }
}
