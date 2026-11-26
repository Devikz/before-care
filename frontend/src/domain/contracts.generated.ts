// Generated from the Pydantic contracts. Run make contracts.

export type CalendarYear = number;
export type Cents = number;
export type Identifier = string;
export type PositiveVersion = number;
export type AcknowledgedAt = string;
export type EventStatus = "observed" | "completed" | "planned" | "hypothetical" | "unknown";
export type Laterality = "left" | "right" | "bilateral" | "midline";
export type Levels = Level[] | null;
export type Level = string;
export type Site = "hospital_outpatient" | "ambulatory_surgery_center" | "office";
export type SubjectScope = "patient" | "relative" | "other" | "unknown";
export type EffectiveDate = string | null;
export type FactKey = string;
export type Hedged = boolean;
export type Negated = boolean;
export type Provenance = TextReference | StructuredReference;
export type Index = number;
export type Sha256 = string;
export type Kind = "text";
export type Quote = string;
export type FieldPointer = string;
export type Kind1 = "structured";
export type FactValue = BooleanValue | IntegerValue | RangeValue | DateValue | TextValue;
export type Kind2 = "boolean";
export type Value = boolean;
export type Kind3 = "integer";
export type FactUnit =
  | "basis_points"
  | "days"
  | "calendar_months"
  | "levels"
  | "score_tenths"
  | "units"
  | "celsius_tenths";
export type FactInteger = number;
export type Kind4 = "range";
export type Kind5 = "date";
export type Value1 = string;
export type Kind6 = "text";
export type EvidenceValueText = string;
export type VerificationVerdict = "supported" | "ambiguous" | "contradicted" | "unverified";
export type VerifiedAt = string;
export type BenefitYear = "calendar_year";
export type EffectiveFrom = string;
export type EffectiveToExclusive = string | null;
export type Jurisdiction = string;
export type Ordering = "deductible_first";
export type SchemaVersion = 1;
export type Synthetic = true;
export type CostShare = Copay | Coinsurance | NoCostShare;
export type Kind7 = "copay";
export type Kind8 = "coinsurance";
export type BasisPoints = number;
export type Kind9 = "none";
export type DeductibleApplies = boolean;
export type Label = string;
/**
 * @minItems 1
 * @maxItems 20
 */
export type Variants = BenefitVariant[];
export type EffectiveFrom1 = string;
export type EffectiveToExclusive1 = string | null;
/**
 * @maxItems 250
 */
export type Documents = DocumentIdentity[];
export type IndexTime = string;
export type Urgency = "routine" | "expedited" | "urgent";
export type IntendedDate = string | null;
export type Levels1 = Level[] | null;
export type OrderedAt = string;
export type ProcedurePhase =
  | "diagnostic_initial"
  | "diagnostic_confirmatory"
  | "ablation_initial"
  | "ablation_repeat"
  | "other";
export type Units = number;
/**
 * @maxItems 250
 */
export type StructuredSources = DocumentIdentity[];
export type AbstainReason = ("no_evidence" | "uncertain" | "budget" | "unavailable") | null;
/**
 * @maxItems 100
 */
export type Facts = FactCandidate[];
export type DurationMinutes = number;
export type DurationDays = number;
export type SchemaVersion1 = 1;
export type ReleaseVersion = string;
export type EffectiveFrom2 = string;
export type EffectiveToExclusive2 = string | null;
/**
 * @minItems 1
 * @maxItems 5
 */
export type AppliesTo = ProcedurePhase[];
export type LcdId = string;
export type ShortText = string;
/**
 * @minItems 1
 * @maxItems 100
 */
export type FactKeys = FactKey[];
export type Amount = number;
export type Anchor = "intended_service" | "index_date";
export type Unit = "days" | "calendar_months";
export type PolicyPredicate =
  FactCompare | EventCount | EventInterval | AllOf | AnyOf | EitherEvidence;
export type Comparator = "eq" | "gt" | "gte" | "lt" | "lte";
export type Op = "compare";
export type PredicateValue = BooleanValue | IntegerValue | DateValue | TextValue;
export type DistinctBy = "event" | "service_day";
export type Op1 = "count_events";
export type CountLimit = number;
export type Anchor1 = ("intended_service" | "index_date") | null;
export type FirstEventStatus = ("observed" | "completed") | null;
export type Op2 = "event_interval";
export type Target = number;
export type Unit1 = "days" | "calendar_months";
/**
 * @minItems 1
 * @maxItems 16
 */
export type Args = PolicyPredicate[];
export type Op3 = "all";
/**
 * @minItems 1
 * @maxItems 16
 */
export type Args1 = PolicyPredicate[];
export type Op4 = "any";
/**
 * @minItems 2
 * @maxItems 8
 */
export type Args2 = PolicyPredicate[];
export type Op5 = "either_evidence";
export type Severity = "blocking" | "review" | "informational";
/**
 * @minItems 1
 * @maxItems 100
 */
export type Requirements = Requirement[];
export type SchemaVersion2 = 1;
/**
 * @minItems 1
 * @maxItems 20
 */
export type ServiceIds = Identifier[];
export type DatasetKind = "public_aggregate";
export type Geography = string;
export type Market = string;
export type Metric = CountMetric | RateMetric;
export type Approximate = boolean;
export type Count = number;
export type AppealDefinition = string | null;
export type Denominator = string | null;
export type Numerator = string;
export type PartialDenialHandling = string | null;
export type Population = string;
export type UnitOfAnalysis = string | null;
export type Kind10 = "count";
export type Label1 = string;
export type CountLimitation = string | null;
export type Kind11 = "rate";
export type Label2 = string;
export type Precision = 0 | 1 | 2;
/**
 * @minItems 1
 * @maxItems 200
 */
export type Metrics = Metric[];
export type Period = string;
export type Population1 = string;
export type Publisher = string;
export type Redistribution = "aggregate_citation" | "local_pending_review";
export type RetrievedAt = string;
export type SchemaVersion3 = 1;
export type ScopeNote = string;
export type SourceUrl = string;
export type Title = string;
export type AuthorRole = "clinician" | "specialist" | "facility" | "patient";
export type AuthoredAt = string;
export type Normalization = "line_endings_v1";
export type TextBody = string;
export type RecordedAt = string;

/**
 * Validate individual Before Care contracts by their named reference.
 */
export interface BeforeCareContracts {
  AccumulatorSnapshot?: AccumulatorSnapshot;
  AtomicFact?: AtomicFact;
  BenefitCatalog?: BenefitCatalog;
  ClaimAllocation?: ClaimAllocation;
  CoverageRecord?: CoverageRecord;
  Episode?: Episode;
  ExtractionBatch?: ExtractionBatch;
  FinanceAssumptionSet?: FinanceAssumptionSet;
  PolicyBundle?: PolicyBundle;
  PublicAggregate?: PublicAggregate;
  SourceDocument?: SourceDocument;
}
export interface AccumulatorSnapshot {
  benefit_year: CalendarYear;
  deductible_remaining_cents: Cents;
  member_id: Identifier;
  oop_remaining_cents: Cents;
  plan_id: Identifier;
  row_version: PositiveVersion;
}
export interface AtomicFact {
  acknowledgement?: EvidenceAcknowledgement | null;
  candidate: FactCandidate;
  episode_id: Identifier;
  extraction: ExtractionTrace;
  fact_id: Identifier;
  verification: EvidenceVerification;
}
export interface EvidenceAcknowledgement {
  acknowledged_at: AcknowledgedAt;
  actor_id: Identifier;
}
export interface FactCandidate {
  context: FactContext;
  effective_date: EffectiveDate;
  fact_key: FactKey;
  hedged: Hedged;
  negated: Negated;
  provenance: Provenance;
  value: FactValue;
}
export interface FactContext {
  event_id?: Identifier | null;
  event_status: EventStatus;
  laterality?: Laterality | null;
  levels?: Levels;
  service_id?: Identifier | null;
  site?: Site | null;
  subject_scope: SubjectScope;
}
export interface TextReference {
  char_end: Index;
  char_start: Index;
  document: DocumentIdentity;
  kind: Kind;
  quote: Quote;
  quote_sha256: Sha256;
}
export interface DocumentIdentity {
  document_id: Identifier;
  sha256: Sha256;
  version: PositiveVersion;
}
export interface StructuredReference {
  field_pointer: FieldPointer;
  field_value_sha256: Sha256;
  kind: Kind1;
  resource: DocumentIdentity;
}
export interface BooleanValue {
  kind: Kind2;
  value: Value;
}
export interface IntegerValue {
  kind: Kind3;
  unit: FactUnit;
  value: FactInteger;
}
export interface RangeValue {
  kind: Kind4;
  lower: FactInteger;
  unit: FactUnit;
  upper: FactInteger;
}
export interface DateValue {
  kind: Kind5;
  value: Value1;
}
export interface TextValue {
  kind: Kind6;
  value: EvidenceValueText;
}
export interface ExtractionTrace {
  extractor_id: Identifier;
  extractor_version: Identifier;
  model_sha256: Sha256 | null;
  prompt_version: Identifier | null;
}
export interface EvidenceVerification {
  reason: FactKey;
  verdict: VerificationVerdict;
  verified_at: VerifiedAt;
  verifier_version: Identifier;
}
export interface BenefitCatalog {
  benefit_year: BenefitYear;
  effective_from: EffectiveFrom;
  effective_to_exclusive?: EffectiveToExclusive;
  jurisdiction: Jurisdiction;
  ordering: Ordering;
  payer_id: Identifier;
  schema_version: SchemaVersion;
  service_category: Identifier;
  synthetic: Synthetic;
  variants: Variants;
}
export interface BenefitVariant {
  annual_deductible_cents: Cents;
  annual_out_of_pocket_cap_cents: Cents;
  cost_share: CostShare;
  deductible_applies: DeductibleApplies;
  label: Label;
  plan_id: Identifier;
}
export interface Copay {
  amount_cents: Cents;
  kind: Kind7;
}
export interface Coinsurance {
  kind: Kind8;
  rate_basis_points: BasisPoints;
}
export interface NoCostShare {
  kind: Kind9;
}
export interface ClaimAllocation {
  allowed_cents: Cents;
  deductible_credit_cents: Cents;
  out_of_pocket_credit_cents: Cents;
  patient_responsibility_cents: Cents;
  payer_responsibility_cents: Cents;
}
export interface CoverageRecord {
  coverage_id: Identifier;
  effective_from: EffectiveFrom1;
  effective_to_exclusive?: EffectiveToExclusive1;
  jurisdiction: Jurisdiction;
  patient_id: Identifier;
  payer_id: Identifier;
  plan_id: Identifier;
  synthetic: Synthetic;
}
export interface Episode {
  coverage_id?: Identifier | null;
  documents?: Documents;
  episode_id: Identifier;
  index_time: IndexTime;
  patient_id: Identifier;
  request: ServiceRequest;
  structured_sources?: StructuredSources;
  synthetic: Synthetic;
}
export interface ServiceRequest {
  clinician_urgency: Urgency;
  intended_date: IntendedDate;
  jurisdiction: Jurisdiction | null;
  laterality: Laterality | null;
  levels: Levels1;
  ordered_at: OrderedAt;
  procedure_phase: ProcedurePhase | null;
  rendering_provider_id?: Identifier | null;
  request_id: Identifier;
  service_id: Identifier;
  site: Site | null;
  units?: Units | null;
}
export interface ExtractionBatch {
  abstain_reason?: AbstainReason;
  episode_id: Identifier;
  facts?: Facts;
  requirement_id: Identifier;
}
export interface FinanceAssumptionSet {
  annual_discount_rate_bps: BasisPoints;
  assumption_id: Identifier;
  denial_recovered: AuthorizationPath;
  first_pass: AuthorizationPath;
  loaded_labor_cents_per_hour: Cents;
  pend_recovered: AuthorizationPath;
  schema_version: SchemaVersion1;
  synthetic: Synthetic;
  unrecovered: AuthorizationPath;
  version: ReleaseVersion;
}
export interface AuthorizationPath {
  allowed_cents: Cents;
  labor_minutes: DurationMinutes;
  paid_claim_bps: BasisPoints;
  patient_collection_bps: BasisPoints;
  patient_delay_days: DurationDays;
  payer_delay_days: DurationDays;
  probability_bps: BasisPoints;
  service_completion_bps: BasisPoints;
  service_delay_days: DurationDays;
  variable_service_cost_cents: Cents;
}
export interface PolicyBundle {
  effective_from: EffectiveFrom2;
  effective_to_exclusive?: EffectiveToExclusive2;
  family_id: Identifier;
  jurisdiction: Jurisdiction;
  payer_id: Identifier;
  requirements: Requirements;
  schema_version: SchemaVersion2;
  service_ids: ServiceIds;
  site: Site;
  synthetic: Synthetic;
  version: ReleaseVersion;
}
export interface Requirement {
  applies_to: AppliesTo;
  citation: PolicyCitation;
  fact_keys: FactKeys;
  label: ShortText;
  lookback: TemporalWindow | null;
  manual_when?: PolicyPredicate | null;
  predicate: PolicyPredicate;
  rationale: ShortText;
  requirement_id: Identifier;
  severity: Severity;
}
export interface PolicyCitation {
  lcd_id: LcdId;
  mcd_version: PositiveVersion;
  section: ShortText;
  source_id: Identifier;
}
export interface TemporalWindow {
  amount: Amount;
  anchor: Anchor;
  unit: Unit;
}
export interface FactCompare {
  comparator: Comparator;
  fact_key: FactKey;
  op: Op;
  target: PredicateValue;
}
export interface EventCount {
  comparator: Comparator;
  distinct_by?: DistinctBy;
  event_fact_key: FactKey;
  history_complete_fact_key: FactKey;
  op: Op1;
  target: CountLimit;
  where?: PolicyPredicate | null;
  window?: TemporalWindow | null;
}
export interface EventInterval {
  anchor?: Anchor1;
  comparator: Comparator;
  first_date_fact_key: FactKey;
  first_event_status?: FirstEventStatus;
  op: Op2;
  second_date_fact_key: FactKey | null;
  target: Target;
  unit: Unit1;
}
export interface AllOf {
  args: Args;
  op: Op3;
}
export interface AnyOf {
  args: Args1;
  op: Op4;
}
export interface EitherEvidence {
  args: Args2;
  op: Op5;
}
export interface PublicAggregate {
  dataset_kind: DatasetKind;
  geography: Geography;
  market: Market;
  metrics: Metrics;
  period: Period;
  population: Population1;
  publisher: Publisher;
  redistribution?: Redistribution;
  retrieved_at: RetrievedAt;
  schema_version: SchemaVersion3;
  scope_note: ScopeNote;
  source_id: Identifier;
  source_pdf_sha256?: Sha256 | null;
  source_url: SourceUrl;
  title: Title;
}
export interface CountMetric {
  approximate?: Approximate;
  count: Count;
  definition: Definition;
  kind: Kind10;
  label: Label1;
  metric_id: FactKey;
}
export interface Definition {
  appeal_definition?: AppealDefinition;
  denominator: Denominator;
  numerator: Numerator;
  partial_denial_handling?: PartialDenialHandling;
  population: Population;
  unit_of_analysis?: UnitOfAnalysis;
}
export interface RateMetric {
  count_limitation?: CountLimitation;
  definition: Definition;
  denominator_count: Count | null;
  kind: Kind11;
  label: Label2;
  metric_id: FactKey;
  numerator_count: Count | null;
  precision: Precision;
  rate_bps: BasisPoints;
}
export interface SourceDocument {
  author_role: AuthorRole;
  authored_at: AuthoredAt;
  episode_id: Identifier;
  identity: DocumentIdentity;
  normalization?: Normalization;
  original_sha256: Sha256;
  original_text: TextBody;
  patient_id: Identifier;
  recorded_at: RecordedAt;
  synthetic: Synthetic;
}
