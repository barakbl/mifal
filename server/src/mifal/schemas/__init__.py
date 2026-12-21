"""Pydantic models mirroring web/src/lib/api/types.ts (the shared contract).

One module per feature; import every name from `mifal.schemas`, not the submodule.
"""

from .design_settings import DesignSettings, DesignSettingsPatch
from .design_publish import DesignPublishRequest, PublishedDemo, PublishedList, UnpublishResult
from .dashboard_tips import DashTipGroup, DashTipRun
from .challenger_numbers import ChallengerGains, ChallengerOwn, ChallengerBrain, ChallengerNumbers, ChallengerPeriod, ChallengerPoint, ChallengerScope
from .agents import (
    AgentDetail, AgentSummary, CLAUDE_MD_SECTIONS, CoderTip, EnvVarNote, ExplorerOutput, Finding,
    KnowledgeDestination, LEARNING_KINDS, LEARNING_TRIGGERS, NO_SECOND_RUN_KINDS, LearningDraft, LearningKind, LearningTrigger, MAX_PLANNER_QUESTIONS, MemoryType,
    Overlap, OverlapKind, PlannerNext, PlannerOutput, CheckStatus, FindingCheck, FindingCheckAnswer, FindingsCheckGroup, FindingsCheckOutput, FindingsCheckReport, RepairFix, RepairOutput, ResearchFinding,
    ResearchItem, ResearchSource, RetroLearning, RetroOutput, Risk, ToggleDecision, VerdictOutput,
)
from .spec_review import SpecRow, SpecVerdict
from .net import (
    ApproveNetRequest, HarnessPlan, LanguageGauges, NetConfig, NetScope, NetState, NetTargets, NetView, OutsideService,
    ServiceStrategy, StartNetRequest, SurfaceItem, SurfaceKind, SurfaceStatus, Survey,
)
from .phone import PhoneRouteShots, PhoneShotPair, PhoneShots, PhoneSkip, PhoneState
from .net_check import BehaviorChange, NetCheckReport, NetCheckStatus
from .net_surface_map import SurfaceDetail, SurfaceMap
from .net_loop import (
    ChildKind, ChildStatus, ChildTicket, DeadCode, DeadCodeStatus, Gauges, LoopStatus, Mutant, NetLoopState, PauseReason, Round,
    StopStatus, SuspectedBug,
)
from .inspector import CardSuggestion, InspectorActionOut, InspectorSuggestion, InspectorEvidence, InspectorNote, InspectorNoteOut, InspectorNotActed, InspectorOutput, InspectorSkipped, InspectorView
from .manager import (
    ManagerAction, ManagerActionResult, ManagerActRequest, ManagerCatalogEntry, ManagerApplyRequest, ManagerCause, ManagerDecision, ManagerEvent, ManagerEventKind, ManagerExpect, ManagerOption, ManagerPauseRequest, ManagerStatus, ACTION_NAMES,
    ManagerDaySummary, ManagerProblem, PremortemBaseRate, PremortemScoreboard, PremortemSignRow, Scoreboard, ScoreboardRow, ScoreBucket, ScoreOpusVsSonnet, ScorePerson, ScoreRate, ScoreStreak, ProblemKind, ProblemState,
)
from .triage import (
    BulkApplyRequest, BulkApplyResult, CloseReason, CloseRequest, RecentTriage, TriageList, TriagePriority, TriageRequest, TriageResult, TriageVia,
    TriageRunnerUp, TriageSkipped, TriageSuggestion, TriageTicket, UndoBatchRequest, UndoBatchResult,
)
from .challenge import (
    Challenge, ChallengeAction, ChallengeActionRequest, ChallengeActionResult, ChallengeActions, ChallengeUndoResult, ChallengeBudget, ChallengeBudgetBlocked, ChallengeBudgetChallenge, ChallengeBudgetWeek, ChallengeCase, ChallengeDetail, ChallengeDismissRequest, ChallengeDropped, ChallengeLastLook, ChallengeEffect, ChallengeEvent, ChallengeEvidence, ChallengeFollowup, ChallengeTicketRequest, ChallengeLookRequest, ChallengeLookResult, ChallengeMarker, ChallengePlain, ChallengeRequestAnswered, ChallengerLook, ChallengerScore, ChallengerScoreRate, LookEvidence, LookFactCheck, Regression, RegressionAnswer, RegressionCandidate, RegressionChangeRequest, RegressionEvent, RegressionGuess, Ruling, ChallengeBudgetLedgerRow, ChallengeCostEstimate, ChallengeCostEstimates, ChallengeEstimateStored,
)
from .challenge_request import ChallengeRequestAnswer, ChallengeRequestOut, LookRequest
from .fact_check import FactCheck, FactCheckCreateRequest, FactCheckDetail, FactCheckRun
from .attention import (
    AttentionAction, AttentionChallenger, AttentionCounts, AttentionItem, AttentionKind, AttentionList, AttentionOption, AttentionPromotion,
)
from .board import (
    BatchItem, BlockerRef, Board, BoardCard, BranchStatus, CardReview, CardRun, CardSandbox, CardVerify,
    CreateBatchOptions, SuggestBoardRequest, SuggestBoardResponse, CreateIssueRequest, CreateIssuesRequest, CreatedIssue, CreatedIssues, DiskBanner, FlakeBudget, IssueComment, IssueDetail,
    MoveIssueRequest, NewTask, ToggleMode, UpdateIssueRequest, WorkflowCounts, WorkflowDetail,
    WorkflowSummary,
)
from .brain import (
    BrainApproveRequest, BrainAutoMerged, BrainChange, BrainNote, BrainNoteType, BrainPending, BrainPendingNote, BrainRetiredNote,
    BrainRawEntry, BrainRawKind, BrainRefusal, BrainRefusalCode, BrainRemoveRequest, BrainSearchHit, BrainView,
    LearningStats, BrainCandidate, KindStats,
)
from .brain_ask import BrainAskChat, BrainAskMessage, BrainAskProposal, BrainAskProposeRequest, BrainAskRequest
from .brain_impact import BrainFillerRequest, BrainFillerResult, BrainImpact, BrainImpactBaseline, BrainImpactNote, BrainImpactSummary, FixedAfter
from .brain_map import (
    BrainMap, BrainMapLink, BrainMapNote, BrainMapPosition, BrainMapPositionsRequest, BrainMapTogether, BrainNoteDetail,
    BrainNoteRecheck, BrainNoteRelated, BrainNoteUse, BrainNoteVersion,
)
from .chat import (
    BoardElement, BoardOp, BoardPayload, ChatQuestion, ChatQuestionOption, ChatSkillRef,
    DraftChatMessage, DraftChatRequest, DraftChatResponse, DraftProposal, FollowUpDraft,
    FollowUpFixed, FollowUpPick, FollowUpsChatRequest, FollowUpsChatResponse, GRILL_ROUND_MAX, GRILL_ROUNDS_MAX, GRILL_SHALLOW_MAX, GRILL_TOTAL_MAX,
    BriefScreen, DesignBrief, FeatureGrillInput, GrillAnswer, GrillContext, GrillFinishRequest, GrillFinishResponse, GrillLevel, GrillOption, GrillPick, GrillRound,
    GrillQuestion, GrillQuestionsRequest, GrillQuestionsResponse, GrillResearchRequest,
    GrillResearchResponse, ManagerChatAction, OpenTicketAction, RetryAction, RunChatAction, RunChatMessage,
    RunChatRequest, RunChatResponse, SplitTask, PREMORTEM_MAX_RISKS, PREMORTEM_MIN_RISKS, PREMORTEM_SIGNS,
    PremortemMeta, PremortemRisk, PremortemSave, PremortemSign, WorkflowChatRequest, WorkflowChatResponse,
)
from .checks import (
    CheckDetail, CheckResult, CheckRunResult, CheckSource, CheckSummary, CommandStatus,
    DetectedCommand, FailureCategory, StepFailureCategory,
)
from .common import (
    AgentRole, BRANCH_PATTERN, BoardColumn, DraftSaved, ENV_NAME_PATTERN, Effort,
    FOLLOW_UP_CATEGORY_MAX, FindingSeverity, FollowUpEffort, FollowUpImpact, GITHUB_SLUG_PATTERN,
    GitHubLogin, Health, MAX_BATCH_TASKS, MAX_NEW_ISSUE_BODY, MAX_NEW_ISSUE_TITLE, MODEL_PATTERN,
    NODE_NAME_PATTERN, NodeType, ProdVerifyMode, ProfileStatus, REPO_ID_PATTERN, REPO_ID_RE,
    RESEARCH_DEFAULT_MODEL, RepoId, ReviewKind, RiskLevel, RunKind, RunStatus, RuntimeState,
    STEP_ID_PATTERN, StepStatus, TICKET_PATTERN, TYPE_ID_PATTERN, TokenUsage, TypeId,
    ValidationIssue, Verdict, WORKFLOW_ID_PATTERN, WORKFLOW_ID_RE, WorkflowId,
)
from .time_report import (
    PhaseStat, Throughput, ThroughputDay, TicketTime, TimePhaseInfo, TimeReport,
)
from .dashboard import (
    DashAttention, DashBreakdownRow, DashBreakdowns, DashDay, DashFailureReason, DashKpiWindow,
    DashKpis, DashLane, DashLive, DashPr, DashReviewer, DashRun, DashStep, DashWorkflow, DashboardResponse,
)
from .followups import (
    CreateFollowUpTicketRequest, FixedFollowUp, FlakyOccurrence, FlakyTestView, TestTimeCheck, TestTimeFile, TestTimePoint, TestTimeView, FollowUpIds,
    FollowUpStatus, FollowUpView, FollowUpsTicketRequest, LinkFollowUpsRequest, TriageSummary,
)
from .merge import (
    BaseHealth, BaseHealthOverride, MergeMethod, MergeOutcome, MergeOutcomeKind, MergeRequest,
    MergeCheckNames, MergeDefaults, MergeRule, MergeRules, MergeRunResult, MergeStageCi, MergeStageRecord, MergeStageStep, MergeStageStability, MergeStageTestTime,
    ReviewedRequest,
)
from .progress import StepProgressData
from .risk import (
    DiffFile, DiffReason, DiffRisk, EffectiveRisk, MAX_GLOB_LENGTH, MAX_RISK_RULES, RiskMode, RiskPathRule, RiskPreview,
    RiskPreviewItem, RiskPreviewRequest, RiskRules, default_risk_paths,
)
from .prod import (
    DeployAgentRequest, DeployAgentResult, DeployAgentTask, DeployChatMessage, DeployChatRequest, DeployChatResponse,
    DeployCommit, DeployedCommit, DeployFile, DeployJob, DeployManagerView, DeployRelease, DeployRisk, DeployRiskLevel,
    DeployRollbackRequest, DeployStartRequest, DeploySummary, DeployTicket, DeployToggle, DeployWarning,
    PROD_RELEASE_PATTERN, PROD_SHA_PATTERN, ProdActionResult, ProdConfig, ProdDryRunRequest,
    ProdRelease, ProdRestoreRequest, ProdResult, ProdSetupApplyRequest, ProdSetupApplyResult,
    ProdSetupChatRequest, ProdSetupChatResponse, ProdSetupItem, ProdSetupSettings, ProdStatus,
    ProdVerifyModeBody, ProdVerifySettings, SmokeCardView, SmokeLastRun, SmokeRunView, SmokeRunning,
    TogglesSetupReveal, TogglesSetupRevealRequest, TogglesSetupStateName, TogglesSetupTicket,
    TogglesSetupView,
)
from .coverage import CoverageNotice, PartCommand, PartKind, PartResult, PartSource, PendingCheckUpdate
from .add_repo import (
    AddJob, AddJobList, AddJobRequest, AddJobStep, AddOptions, GitHubOwners, GitHubRepoItem, GitHubRepoList,
    IgnoreRequest, IgnoreResult, JobKind, JobStatus, JobStepId, JobStepStatus, NameFree, ParsedRef, ParseRefRequest,
    ReviewFile, ReviewRequest, ReviewResult,
)
from .fs_browse import (
    Crumb, FolderEntry, FolderListing, FolderRef, FolderVerdict, FolderVerdictKind, MkdirRequest, MkdirResult, Shortcut,
)
from .repos import (
    AddRepoRequest, AddRepoResult, EnvCandidate, ExploreRequest, KnowledgePrResult, LastRepoRequest,
    PathCompletion, PathEntry, PathInspection, RepoConflict, RepoCounts, RepoList, RepoProfile,
    RepoProfileView, RepoState, RepoSummary, UpdateRepoRequest, VerifiedCommand,
)
from .review import (
    AcceptDesignRequest, AnswerReviewRequest, CloseFailedRequest, CloseReviewRequest, FinishDesignRequest, SEND_BACK_NOTE_MAX,
    OneMoreRound,
    SendBackRequest,
)
from .context import (
    ContextOrigin, ContextReport, ContextWarning, HiddenItem, HiddenKind, PromptSection, RepoContextStats, RoleContextStats, RunContext,
    RunContextStep, SectionHistory, SectionPoint, ToolWeight, TurnContext,
)
from .web import WebAnswerRequest, WebAnswerResult, WebChoice, WebChoiceKind, WebHostRequest, WebRequestStatus, WebRunState, WebReviewState
from .runs import (
    Activation, ActivationError, BaselineRef, WaitingOn, DiffFileStat, DoctorCheck, DoctorReport,
    ERROR_REASONS, ExpectedCard, ExploreResult, FeedbackRef, FindingCounts, IssueRef, JoinState,
    PrRef, RepairRecord, ResearchAgentRecord, RetroRecord, RetryRequest, ReviewDepth, RunDetail,
    RunError, RunEvent, RunRecord, RunRef, RunSummary, ServerEvent, SetupRecord,
    ReusedTest, StepDetail, StepFiles, StepRecord, StepReview, StorySentence,  VerifyInfo, Handoff, RoundNotes, TestChange, WhereToLook,
    pr_url_from_issue,
)
from .shots import AcceptedFinding, ShotsWaiver  # noqa: F401
from .run_origin import ActorAction, ActorKind, RerunReason, ReplanOf, RunActor, RunOriginFields, StepOriginFields, StepRerun  # noqa: F401
from .runtime import RuntimeStatus
from .decisions import Decision, DecisionChange, MAX_OPTIONS, MIN_OPTIONS, PlannerQuestion, QuestionOption
from .model_override import CoderModelPreset, IssueModel, IssueModelBody, ModelChange, ModelEffort, ModelEstimate, ModelFamily
from .autonomy import Autonomy, AutonomySettings, ChangeDecisionRequest, DecisionHold, IssueAutonomy, IssueAutonomyBody, DEFAULT_AUTONOMY
from .contract import (
    ApiConventions, ApiField, ApiInventory, ApiModel, ApiRoute, ApiStream, ContractFormat, ContractFragment,
)
from .stubs import Stub
from .daily_recap import DailyRecap, RecapBrain, RecapChallenger, RecapCounts, RecapFailed, RecapItem, RecapMerged, RecapTicket
from .daily import (
    DailyStatus, EntryKind, ItemStatus, ActionItemOut, AgentReportOut, AskedAgent, ChallengeAnswerOut, ChallengerReportOut, DailyEntry, DailyItem, DailyItemRequest, DailyList, DailyMessageRequest,
    DailyParticipant, DailyPreview, DailyState, DailySummary, DailyUserRequest, DailyView, ScrumSummaryOut, ScrumTurnOut,
    StartDailyRequest,
)
from .verify_sandbox import SandboxDecisionAction, SandboxHold, SandboxStage
from .sandbox import (
    SANDBOX_NAME_PATTERN, SandboxConfig, SandboxDefaultBody, SandboxJobRef, SandboxResult, SandboxTestResult, SandboxView,
)
from .sandbox_ssh import SshAccessResult, SshConfigBlock, SshConfigWriteBody, SshPrereqItem, SshPrereqResult, SshSpec
from .sandbox_setup import (
    SandboxApplyRequest, SandboxApplyResult, SandboxDraft, SandboxProofJob, SandboxProofRequest, SandboxReason,
    SandboxRepair, SandboxSetupChatRequest, SandboxSetupChatResponse,
)
from .publish import (
    PublishCreated, PublishItem, PublishList, PublishFilesRequest, PublishMode, PublishSettings, PublishSettingsView, PublishState,
    PublishReportRequest, PublishUploadFile, PublishUploadRequest, PublishZipRequest, RELATIVE_PATH_PATTERN, ShotsInfo, check_relative_path,
)
from .settings import (
    ChatServiceStatus, ChatSettings, ChatStatus, DEFAULT_AUTO_TAKE_AUTHORS,
    DEFAULT_MANAGER_CAP_USD, DEFAULT_MANAGER_ESCALATION_MODEL, DEFAULT_MANAGER_MAX_AUTO, DEFAULT_MANAGER_MODEL, DEFAULT_MANAGER_REVIEW_MODEL,
    DEFAULT_MANAGER_STUCK_FACTOR, DEFAULT_MANAGER_SWEEP_S, ManagerLevel, ManagerEffort, DEFAULT_REPO_MAX_CONCURRENT, DEFAULT_TEST_MAP_GLOBAL_FILES, DEFAULT_CHALLENGER_LOOK_MAX_USD, DEFAULT_CHALLENGER_MODEL, DEFAULT_CHALLENGER_OWNER_CARDS, DEFAULT_CHALLENGER_OWN_ACTIONS, DEFAULT_CHALLENGER_WEEKLY_CAP_USD, ChallengerSettings, EffectiveManager, GlobalSettings, ManagerDefaults, ManagerSettings, PHASE2_DEFAULTS, RepoSettings, RepoSettingsView, WebAccessSettings, WebAddedHost, Weekday,
    RuntimeLimits, RuntimeLimitsOverride, RuntimeSettings, UpdateCommit, UpdateState,
)
from .skills import (
    ActiveSkill, ApplySkillUpdateRequest, ApproveSkillRequest, CheckSkillUpdatesRequest,
    MAX_SKILL_BUDGET_USD, PutSkillRulesRequest, RollbackSkillRequest, SKILL_CHAT_TYPES, SKILL_DOES,
    SKILL_EXTRA_TOOLS, SKILL_ICON_PATTERN, SKILL_ID_PATTERN, SKILL_LABEL_MAX, SkillCandidate,
    SkillChatType, SkillDetail, SkillDoes, SkillExtraTool, SkillFile, SkillFileDiff, SkillHubResult,
    SkillHubSearchResponse, SkillImportFailure, SkillImportPreview, SkillImportRequest,
    SkillImportResult, SkillRule, SkillRuleEntry, SkillRuleState, SkillScope, SkillSource,
    SkillSourceKind, SkillUpdatePreview, SkillUpdateStatus, SkillUsageBucket, SkillUsageItem,
    SkillUsageReport, SkillVersionView, SkillView, UpdateSkillRequest,
)
from .screens import ScreenRequest, ScreenStateShots, ScreenStatus, ScreenStatusName, ScreensState
from .ideas import (
    AddNote, BriefSave, BriefVersion, BriefVersions, CloseIdea, IdeaCreated, IdeaFile, IdeaLink, IdeaLinkKind, IdeaList, LinkIn, SketchOps, SketchSave, SketchView, TicketState, IdeaMaturity, IdeaNote, IdeaPatch, IdeaSource, IdeaStatus, IdeaView, MAX_IDEA_TEXT, NewIdea,
)
from .idea_ai import (
    AiEstimates, IdeaAskChip, IdeaAskReq, IdeaAskRes, IdeaChatProposal, IdeaChatSend, IdeaFindingKind, GrillDepth, IdeaChatMessage, IdeaChatState,
    IdeaGrillFinishReq, IdeaGrillFinishRes, IdeaGrillQuestionsReq, IdeaGrillQuestionsRes, IdeaReviewApply, IdeaReviewFinding,
    IdeaReview, IdeaReviewScore, IdeaReviewTarget,
)
from .idea_triage import IdeaQuestionChoice, IdeaTriageImage, IdeaTriageMode, IdeaTriagePreview, IdeaTriageQuestion, IdeaTriageRequest, IdeaTriageResult, IdeaTriagedTicket, IdeaTriageTicket
from .surprise import (
    SurpriseBoard, SurpriseCard, SurpriseEstimate, SurpriseEvidence, SurpriseReject, SurpriseRejected, SurpriseRisk, SurpriseRound, SurpriseSize,
    SurpriseState, SurpriseSuggest, SurpriseTake, SurpriseTaken, SurpriseTicket,
)
from .spec import AnswerItem, SaveAnswersRequest, Requirement, RequirementKind, Verify
from .design_feedback import FeedbackRefineRequest, ReviewComment, ReviewImport, ReviewViewport
from .studio_trace import JobStep, JobStepKind, JobTraceCounts, JobTracePage
from .studio_finish import Restated, RestatedCheck
from .studio import (
    AddPinRequest, ApplyRequest, ChatElement, ChatMessage, ChatState, ChatSuggestion, SuggestionRef, DesignOptionState, DesignVersion, PatchPinRequest, Pin, PinStatus, RestoreRequest, SendChatRequest, VersionKind,
    BulkDecisionRequest, BulkDecisionResult, DecisionRequest, FinishGate, MissingShot, ShotOverrideRequest, FinishRequest, FinishResult, FinishTicket, Flow, FlowElement, FlowEnd, FlowFrom, FlowKind, SplitDraft, SplitProposal, SplitScreen, FinishResultItem, FinishPr, PinSource, ReviewInfo, ReviewState, ReviewStatus, ReviewerRef, Shot, ShotsState, ShotsStatus, BringFrom, DirectionDraft, DirectionsProposal, DirectionsRequest, OptionsPlan, OptionsRound, PlannedOption, StartOptionsRequest,
    ApproveBriefRequest, BriefState, DesignProfileState, ProfileScreenshot, RaiseBudgetRequest, SaveBriefRequest, STUDIO_DEFAULT_BUDGET_USD, StartStudioJobRequest, StudioJob, StudioJobPhase, StudioJobStatus, StudioState,
)
from .stack import (
    FinalPr, FinalPrState, ReplacedPr, RunHold, RunStack, StackHold, StackRef, StackState, SubTicket,
)
from .trace import (
    TraceEntry, TraceKind, TracePage, TraceResultData,
)
from .workflow import (
    AgentNode, BUILTIN_TYPES, CHECK_KINDS, CLAIM_LABEL_PREFIX, CheckKind, CheckNode,
    ClaimIssueRequest, CreateWorkflowContent, CreateWorkflowCopy, CreateWorkflowEmpty,
    CreateWorkflowImport, CreateWorkflowRequest, CreateWorkflowTemplate, CreateWorkflowTypeRequest,
    EndNode, JoinNode, NODE_OUTCOMES, Outcome, Position, ProdVerifyNode, PublishRequest,
    ROLE_OUTCOMES, NetNode, ResearchNode, ReviewNode, SETUP_TARGET, StudioNode, SetActiveVersionRequest, StartNode,
    StepNodeType, TypeUsage, UpdateWorkflowRequest, UpdateWorkflowTypeRequest, WORKFLOW_COLORS,
    WORKFLOW_ICONS, WorkflowColor, WorkflowEdge, WorkflowGraph, WorkflowIcon, WorkflowMeta,
    WorkflowNode, WorkflowTemplateInfo, WorkflowType, WorkflowVersion, WorkflowVersionInfo,
)

from .scorecard import ScorecardList, ScorecardOut  # noqa: F401

__all__ = [
    "FactCheck", "FactCheckCreateRequest", "FactCheckDetail", "FactCheckRun",
    "ChallengerGains", "ChallengerOwn", "ChallengerBrain", "ChallengerNumbers", "ChallengerPeriod", "ChallengerPoint", "ChallengerScope",
    "Challenge", "ChallengeAction", "ChallengeActionRequest", "ChallengeActionResult", "ChallengeActions", "ChallengeUndoResult", "ChallengeBudget", "ChallengeBudgetBlocked", "ChallengeBudgetChallenge", "ChallengeBudgetWeek", "ChallengeCase", "ChallengeDetail", "ChallengeDismissRequest", "ChallengeDropped", "ChallengeLastLook", "ChallengeEffect", "ChallengeEvent", "ChallengeEvidence", "ChallengeFollowup", "ChallengeTicketRequest", "ChallengeLookRequest", "ChallengeLookResult", "ChallengeMarker", "ChallengePlain", "ChallengeRequestAnswer", "ChallengeRequestAnswered", "ChallengeRequestOut", "LookRequest", "ChallengerLook", "ChallengerScore", "ChallengerScoreRate", "LookEvidence", "LookFactCheck", "Regression", "RegressionAnswer", "RegressionCandidate", "RegressionChangeRequest", "RegressionEvent", "RegressionGuess", "Ruling", "ChallengeBudgetLedgerRow", "ChallengeCostEstimate", "ChallengeCostEstimates", "ChallengeEstimateStored",
    "BrainFillerRequest", "BrainFillerResult", "BrainImpact", "BrainImpactBaseline", "BrainImpactNote", "BrainImpactSummary", "FixedAfter",
    "AiEstimates", "IdeaAskChip", "IdeaAskReq", "IdeaAskRes", "IdeaChatProposal", "IdeaChatSend", "IdeaFindingKind", "GrillDepth", "IdeaChatMessage", "IdeaChatState", "IdeaGrillFinishReq", "IdeaGrillFinishRes", "IdeaGrillQuestionsReq", "IdeaGrillQuestionsRes", "IdeaReviewApply", "IdeaReviewFinding", "IdeaReview", "IdeaReviewScore", "IdeaReviewTarget",
    "IdeaQuestionChoice", "IdeaTriageImage", "IdeaTriageMode", "IdeaTriagePreview", "IdeaTriageQuestion", "IdeaTriageRequest", "IdeaTriageResult", "IdeaTriagedTicket", "IdeaTriageTicket",
    "SurpriseBoard", "SurpriseCard", "SurpriseEstimate", "SurpriseEvidence", "SurpriseReject", "SurpriseRejected", "SurpriseRisk", "SurpriseRound", "SurpriseSize", "SurpriseState", "SurpriseSuggest", "SurpriseTake", "SurpriseTaken", "SurpriseTicket",
    "AddNote", "BriefSave", "BriefVersion", "BriefVersions", "CloseIdea", "IdeaFile", "IdeaLink", "IdeaLinkKind", "LinkIn", "SketchOps", "SketchSave", "SketchView", "TicketState", "IdeaCreated", "IdeaList", "IdeaMaturity", "IdeaNote", "IdeaPatch", "IdeaSource", "IdeaStatus", "IdeaView", "MAX_IDEA_TEXT", "NewIdea",
    "AddJob", "AddJobList", "AddJobRequest", "AddJobStep", "AddOptions", "GitHubOwners", "GitHubRepoItem", "GitHubRepoList",
    "IgnoreRequest", "IgnoreResult", "JobKind", "JobStatus", "JobStepId", "JobStepStatus", "NameFree", "ParsedRef", "ParseRefRequest",
    "ReviewFile", "ReviewRequest", "ReviewResult",
    "DesignSettings", "DesignSettingsPatch",
    "PhoneRouteShots", "PhoneShotPair", "PhoneShots", "PhoneSkip", "PhoneState",
    "ContextOrigin", "ContextReport", "ContextWarning", "HiddenItem", "HiddenKind", "PromptSection", "RepoContextStats", "RoleContextStats", "RunContext",
    "RunContextStep", "SectionHistory", "SectionPoint", "ToolWeight", "TurnContext",
    "DailyStatus", "EntryKind", "ItemStatus", "ActionItemOut", "AgentReportOut", "AskedAgent", "ChallengeAnswerOut", "ChallengerReportOut", "DailyEntry", "DailyItem", "DailyItemRequest", "DailyList",
    "DailyMessageRequest", "DailyParticipant", "DailyRecap", "RecapBrain", "RecapChallenger", "RecapCounts", "RecapFailed", "RecapItem", "RecapMerged", "RecapTicket", "DailyPreview", "DailyState", "DailySummary", "DailyUserRequest", "DailyView",
    "ScrumSummaryOut", "ScrumTurnOut", "StartDailyRequest",
    "BulkApplyRequest", "BulkApplyResult", "CloseReason", "CloseRequest", "RecentTriage", "TriageList", "TriagePriority", "TriageRequest", "TriageResult", "TriageVia",
    "TriageRunnerUp", "TriageSkipped", "TriageSuggestion", "TriageTicket", "UndoBatchRequest", "UndoBatchResult",
    "ManagerAction", "ManagerActionResult", "ManagerActRequest", "ManagerChatAction", "AttentionPromotion", "ManagerApplyRequest", "ManagerCause", "ManagerDecision", "ManagerEvent", "ManagerEventKind", "ManagerExpect",
    "ManagerDaySummary", "PremortemBaseRate", "PremortemScoreboard", "PremortemSignRow", "Scoreboard", "ScoreboardRow", "ScoreBucket", "ScoreOpusVsSonnet", "ScorePerson", "ScoreRate", "ScoreStreak", "ManagerOption", "ManagerPauseRequest", "ManagerStatus", "ACTION_NAMES", "ManagerProblem", "ProblemKind", "ProblemState",
    "DiffFile", "DiffReason", "DiffRisk", "EffectiveRisk", "MAX_GLOB_LENGTH", "MAX_RISK_RULES", "RiskMode", "RiskPathRule",
    "RiskPreview", "RiskPreviewItem", "RiskPreviewRequest", "RiskRules", "default_risk_paths",
    "Activation", "ActivationError", "ActiveSkill", "AddRepoRequest", "AddRepoResult",
    "CardSuggestion", "InspectorActionOut", "InspectorSuggestion", "InspectorEvidence", "InspectorNote", "InspectorNoteOut", "InspectorNotActed", "InspectorOutput", "InspectorSkipped", "InspectorView",
    "AgentDetail", "AgentNode", "AgentRole", "AgentSummary", "AnswerReviewRequest",
    "AttentionAction", "AttentionChallenger", "AttentionCounts", "AttentionItem", "AttentionKind", "AttentionList", "AttentionOption",
    "ApplySkillUpdateRequest", "ApproveSkillRequest", "BRANCH_PATTERN", "BUILTIN_TYPES",
    "BaseHealth", "BaseHealthOverride", "BaselineRef", "WaitingOn", "BatchItem", "BlockerRef", "Board", "DiskBanner", "FlakeBudget",
    "BoardCard", "BoardColumn", "BoardElement", "BoardOp", "BoardPayload", "BrainApproveRequest", "BrainAskChat", "BrainAskMessage", "BrainAskProposal", "BrainAskProposeRequest", "BrainAskRequest", "BrainCandidate", "BrainAutoMerged",
    "BrainChange", "BrainNote", "BrainNoteType", "BrainPending", "BrainPendingNote", "BrainRetiredNote",
    "BrainMap", "BrainMapLink", "BrainMapNote", "BrainMapPosition", "BrainMapPositionsRequest", "BrainMapTogether", "BrainNoteDetail", "BrainNoteRecheck", "BrainNoteRelated", "BrainNoteUse", "BrainNoteVersion", "BrainRawEntry", "BrainRawKind", "BrainRefusal", "BrainRefusalCode", "BrainRemoveRequest", "BrainSearchHit", "BrainView", "BranchStatus", "CHECK_KINDS",
    "CLAIM_LABEL_PREFIX", "CLAUDE_MD_SECTIONS", "CardReview", "CardRun", "CardSandbox", "CardVerify",
    "ChatQuestion", "ChatQuestionOption", "ChatServiceStatus", "ChatSettings", "ChatSkillRef",
    "CoderTip", "CoderModelPreset", "IssueModel", "IssueModelBody", "ModelChange", "ModelEffort", "ModelEstimate", "ModelFamily", "DashTipGroup", "DashTipRun", "ChatStatus", "CheckDetail", "CheckKind", "CheckNode", "CheckResult", "CheckRunResult",
    "CheckSkillUpdatesRequest", "CheckSource", "CheckSummary", "ClaimIssueRequest",
    "AcceptDesignRequest", "CloseFailedRequest", "CloseReviewRequest", "FinishDesignRequest", "CommandStatus", "CreateFollowUpTicketRequest",
    "CreateIssueRequest", "CreateIssuesRequest", "CreateWorkflowContent", "CreateWorkflowCopy",
    "CreateWorkflowEmpty", "CreateWorkflowImport", "CreateWorkflowRequest",
    "CreateWorkflowTemplate", "CreateWorkflowTypeRequest", "CreatedIssue", "SuggestBoardRequest", "SuggestBoardResponse", "CreatedIssues", "CreateBatchOptions",
    "PhaseStat", "Throughput", "ThroughputDay", "TicketTime", "TimePhaseInfo", "TimeReport",
    "DEFAULT_AUTO_TAKE_AUTHORS", "DEFAULT_REPO_MAX_CONCURRENT", "DEFAULT_MANAGER_CAP_USD", "DEFAULT_MANAGER_ESCALATION_MODEL", "DEFAULT_MANAGER_MAX_AUTO", "DEFAULT_MANAGER_MODEL", "DEFAULT_MANAGER_REVIEW_MODEL",
    "DEFAULT_MANAGER_STUCK_FACTOR", "DEFAULT_MANAGER_SWEEP_S", "ManagerLevel", "ManagerEffort", "DEFAULT_TEST_MAP_GLOBAL_FILES", "DashAttention", "DashBreakdownRow",
    "DashBreakdowns", "DashDay", "DashFailureReason", "DashKpiWindow", "DashKpis", "DashLane",
    "DashLive", "DashPr", "DashReviewer", "DashRun", "DashStep", "DashWorkflow", "DashboardResponse",
    "DetectedCommand", "DiffFileStat", "DoctorCheck", "DoctorReport", "DraftChatMessage",
    "DraftChatRequest", "DraftChatResponse", "DraftProposal", "DraftSaved", "ENV_NAME_PATTERN",
    "ERROR_REASONS", "Effort", "EndNode", "EnvCandidate", "EnvVarNote", "ExpectedCard",
    "ExploreRequest", "ExploreResult", "ExplorerOutput", "FOLLOW_UP_CATEGORY_MAX",
    "FailureCategory", "FeedbackRef", "Finding", "FindingCounts", "FindingSeverity",
    "FixedFollowUp", "FlakyOccurrence", "FlakyTestView", "TestTimeCheck", "TestTimeFile", "TestTimePoint", "TestTimeView", "FollowUpDraft", "FollowUpEffort",
    "FollowUpFixed", "FollowUpIds", "FollowUpImpact", "FollowUpPick", "FollowUpStatus",
    "FollowUpView", "TriageSummary", "FollowUpsChatRequest", "FollowUpsChatResponse", "FollowUpsTicketRequest",
    "GITHUB_SLUG_PATTERN", "GRILL_ROUND_MAX", "GRILL_ROUNDS_MAX", "GRILL_SHALLOW_MAX", "GRILL_TOTAL_MAX", "GrillPick", "GrillRound", "GitHubLogin", "GlobalSettings", "GrillAnswer",
    "BriefScreen", "DesignBrief", "FeatureGrillInput", "GrillContext", "GrillFinishRequest", "GrillFinishResponse", "GrillLevel", "GrillOption",
    "GrillQuestion", "GrillQuestionsRequest", "GrillQuestionsResponse", "GrillResearchRequest",
    "GrillResearchResponse", "Health", "IssueComment", "IssueDetail", "IssueRef", "JoinNode",
    "JoinState", "KnowledgeDestination", "KnowledgePrResult", "LastRepoRequest", "LearningDraft",
    "KindStats", "LEARNING_KINDS", "LEARNING_TRIGGERS", "NO_SECOND_RUN_KINDS", "LearningKind", "LearningStats", "LearningTrigger", "LinkFollowUpsRequest", "MAX_BATCH_TASKS",
    "MAX_NEW_ISSUE_BODY", "MAX_NEW_ISSUE_TITLE", "MAX_PLANNER_QUESTIONS", "MAX_SKILL_BUDGET_USD",
    "MODEL_PATTERN", "MemoryType", "MergeMethod", "MergeOutcome", "MergeOutcomeKind",
    "MergeCheckNames", "MergeDefaults", "MergeRequest", "MergeRule", "MergeRules", "MergeRunResult", "MergeStageCi", "MergeStageStability", "MergeStageTestTime", "MergeStageRecord",
    "MergeStageStep", "MoveIssueRequest", "NODE_NAME_PATTERN", "NODE_OUTCOMES", "NewTask",
    "NodeType", "OpenTicketAction", "Outcome", "Overlap", "OverlapKind", "PHASE2_DEFAULTS",
    "Crumb", "FolderEntry", "FolderListing", "FolderRef", "FolderVerdict", "FolderVerdictKind", "MkdirRequest",
    "MkdirResult", "Shortcut", "PROD_RELEASE_PATTERN", "PROD_SHA_PATTERN", "PathCompletion", "PathEntry", "PathInspection",
    "DeployAgentRequest", "DeployAgentResult", "DeployAgentTask", "DeployChatMessage", "DeployChatRequest",
    "DeployChatResponse", "DeployFile", "DeployRisk", "DeployRiskLevel", "DeploySummary", "DeployedCommit",
    "DeployCommit", "DeployJob", "DeployManagerView", "DeployRelease", "DeployRollbackRequest", "DeployStartRequest",
    "DeployTicket", "DeployToggle", "DeployWarning", "PlannerNext", "PlannerOutput", "Position", "PrRef", "ProdActionResult", "ProdConfig",
    "ProdDryRunRequest", "ProdRelease", "ProdRestoreRequest", "ProdResult", "ProdSetupApplyRequest",
    "ProdSetupApplyResult", "ProdSetupChatRequest", "ProdSetupChatResponse", "ProdSetupItem",
    "ProdSetupSettings", "ProdStatus", "ProdVerifyMode", "ProdVerifyModeBody", "ProdVerifyNode",
    "ProdVerifySettings", "ProfileStatus", "PublishRequest", "PutSkillRulesRequest",
    "REPO_ID_PATTERN", "REPO_ID_RE", "RESEARCH_DEFAULT_MODEL", "ROLE_OUTCOMES", "RepairFix",
    "CheckStatus", "FindingCheck", "FindingCheckAnswer", "FindingsCheckGroup", "FindingsCheckOutput", "FindingsCheckReport",
    "RepairOutput", "RepairRecord", "ReplacedPr", "RepoConflict", "RepoCounts", "RepoId",
    "RepoList", "RepoProfile", "CoverageNotice", "PartCommand", "PartKind", "PartResult", "PartSource", "PendingCheckUpdate", "RepoProfileView", "DEFAULT_CHALLENGER_LOOK_MAX_USD", "DEFAULT_CHALLENGER_MODEL", "DEFAULT_CHALLENGER_OWNER_CARDS", "DEFAULT_CHALLENGER_OWN_ACTIONS", "DEFAULT_CHALLENGER_WEEKLY_CAP_USD", "ChallengerSettings", "EffectiveManager", "ManagerDefaults", "ManagerCatalogEntry", "ManagerSettings", "RepoSettings", "RepoSettingsView", "DesignPublishRequest", "PublishedDemo", "PublishedList", "UnpublishResult", "PublishCreated", "PublishItem", "PublishList", "PublishFilesRequest", "PublishMode", "PublishSettings", "PublishSettingsView", "PublishReportRequest", "PublishState", "PublishUploadFile", "PublishUploadRequest", "PublishZipRequest", "RELATIVE_PATH_PATTERN", "ShotsInfo", "check_relative_path", "WebAccessSettings", "WebAddedHost", "Weekday", "RepoState",
    "RepoSummary", "ResearchAgentRecord", "ResearchFinding", "ResearchItem", "ResearchNode",
    "ResearchSource", "RetroLearning", "RetroOutput", "RetroRecord", "RetryAction", "RetryRequest",
    "WebAnswerRequest", "WebAnswerResult", "WebChoice", "WebChoiceKind", "WebHostRequest", "WebRequestStatus", "WebRunState", "WebReviewState",
    "ReviewDepth", "ReviewKind", "ReviewNode", "NetNode", "StudioNode", "ReviewedRequest", "Risk", "RiskLevel",
    "RollbackSkillRequest", "RunChatAction", "RunChatMessage", "RunChatRequest", "RunChatResponse",
    "ApiConventions", "ApiField", "ApiInventory", "ApiModel", "ApiRoute", "ApiStream", "ContractFormat", "ContractFragment",
    "SANDBOX_NAME_PATTERN", "SandboxConfig", "SandboxDecisionAction", "SandboxHold", "SandboxStage", "SandboxDefaultBody", "SandboxJobRef", "SandboxResult", "SandboxTestResult",
    "SandboxView", "SshAccessResult", "SshConfigBlock", "SshConfigWriteBody", "SshPrereqItem", "SshPrereqResult", "SshSpec", 
    "SandboxApplyRequest", "SandboxApplyResult", "SandboxDraft", "SandboxProofJob", "SandboxProofRequest",
    "SandboxReason", "SandboxRepair", "SandboxSetupChatRequest", "SandboxSetupChatResponse", "Stub", "Decision", "DecisionChange", "PlannerQuestion", "QuestionOption", "MAX_OPTIONS", "MIN_OPTIONS", "Autonomy", "AutonomySettings", "ChangeDecisionRequest", "DecisionHold", "IssueAutonomy", "IssueAutonomyBody", "DEFAULT_AUTONOMY", "Handoff", "RoundNotes", "TestChange", "WhereToLook",
    "RunDetail", "RunError", "RunEvent", "RunKind", "RunRecord", "RunRef", "RunStack", "RunStatus",
    "RunSummary", "RuntimeLimits", "RuntimeLimitsOverride", "RuntimeSettings", "RuntimeState",
    "RuntimeStatus", "SEND_BACK_NOTE_MAX", "SETUP_TARGET", "SKILL_CHAT_TYPES", "SKILL_DOES",
    "SKILL_EXTRA_TOOLS", "SKILL_ICON_PATTERN", "SKILL_ID_PATTERN", "SKILL_LABEL_MAX",
    "STEP_ID_PATTERN", "OneMoreRound", "SendBackRequest", "ServerEvent", "SetActiveVersionRequest", "SetupRecord", "StepProgressData",
    "SkillCandidate", "SkillChatType", "SkillDetail", "SkillDoes", "SkillExtraTool", "SkillFile",
    "SkillFileDiff", "SkillHubResult", "SkillHubSearchResponse", "SkillImportFailure",
    "SkillImportPreview", "SkillImportRequest", "SkillImportResult", "SkillRule", "SkillRuleEntry",
    "SkillRuleState", "SkillScope", "SkillSource", "SkillSourceKind", "SkillUpdatePreview",
    "SkillUpdateStatus", "SkillUsageBucket", "SkillUsageItem", "SkillUsageReport",
    "SkillVersionView", "SkillView", "SmokeCardView", "SmokeLastRun", "SmokeRunView",
    "SmokeRunning", "SplitTask", "PREMORTEM_MAX_RISKS", "PREMORTEM_MIN_RISKS", "PREMORTEM_SIGNS", "PremortemMeta", "PremortemRisk", "PremortemSave", "PremortemSign", "FinalPr", "FinalPrState", "RunHold", "StackHold", "StackRef", "StackState", "StartNode", "StepDetail", "StorySentence",
    "ReusedTest", "StepFailureCategory", "StepFiles", "StepNodeType", "StepRecord", "StepReview", "ShotsWaiver", "AcceptedFinding", "ActorAction", "ActorKind", "RerunReason", "ReplanOf", "RunActor", "RunOriginFields", "StepOriginFields", "StepRerun", "StepStatus", "STUDIO_DEFAULT_BUDGET_USD", "StudioJob", "StudioJobPhase", "StudioJobStatus", "JobStep", "JobStepKind", "JobTraceCounts", "JobTracePage", "StudioState", "RaiseBudgetRequest", "StartStudioJobRequest", "ApproveBriefRequest", "BriefState", "SaveBriefRequest", "BulkDecisionRequest", "BulkDecisionResult", "DecisionRequest", "FinishGate", "AnswerItem", "SaveAnswersRequest", "Requirement", "RequirementKind", "Verify", "MissingShot", "ShotOverrideRequest", "ScreenRequest", "ScreenStateShots", "ScreenStatus", "ScreenStatusName", "ScreensState", "FinishRequest", "FinishResult", "FinishTicket", "Flow", "FlowElement", "FlowEnd", "FlowFrom", "FlowKind", "SplitDraft", "SplitProposal", "Restated", "RestatedCheck", "SplitScreen", "FinishResultItem", "FinishPr", "PinSource", "FeedbackRefineRequest", "ReviewComment", "ReviewImport", "ReviewViewport", "ReviewInfo", "ReviewState", "ReviewStatus", "ReviewerRef", "Shot", "ShotsState", "ShotsStatus", "AddPinRequest", "ApplyRequest", "ChatElement", "ChatMessage", "ChatState", "ChatSuggestion", "SuggestionRef", "DesignOptionState", "DesignVersion", "PatchPinRequest", "Pin", "PinStatus", "RestoreRequest", "SendChatRequest", "VersionKind", "DesignProfileState", "ProfileScreenshot", "BringFrom", "DirectionDraft", "DirectionsProposal", "DirectionsRequest", "OptionsPlan", "OptionsRound", "PlannedOption", "StartOptionsRequest",
    "SurfaceDetail", "SurfaceMap", "ChildKind", "ChildStatus", "ChildTicket", "DeadCode", "DeadCodeStatus", "Gauges", "LoopStatus", "Mutant", "NetLoopState", "PauseReason", "Round",
    "StopStatus", "SuspectedBug",
    "ApproveNetRequest", "BehaviorChange", "NetCheckReport", "NetCheckStatus", "HarnessPlan", "LanguageGauges", "NetConfig", "NetScope", "NetState", "NetTargets", "NetView", "OutsideService",
    "ServiceStrategy", "StartNetRequest", "SurfaceItem", "SurfaceKind", "SurfaceStatus", "Survey",
    "SpecRow", "SpecVerdict", "SubTicket", "TICKET_PATTERN", "TYPE_ID_PATTERN", "ToggleDecision", "ToggleMode",
    "TogglesSetupReveal", "TogglesSetupRevealRequest", "TogglesSetupStateName",
    "TogglesSetupTicket", "TogglesSetupView", "TokenUsage", "TraceEntry", "TraceKind", "TracePage",
    "TraceResultData", "TypeId", "TypeUsage", "UpdateCommit", "UpdateIssueRequest",
    "UpdateRepoRequest", "UpdateSkillRequest", "UpdateState", "UpdateWorkflowRequest",
    "UpdateWorkflowTypeRequest", "ValidationIssue", "Verdict", "VerdictOutput", "VerifiedCommand",
    "VerifyInfo", "WORKFLOW_COLORS", "WORKFLOW_ICONS", "WORKFLOW_ID_PATTERN", "WORKFLOW_ID_RE",
    "WorkflowChatRequest", "WorkflowChatResponse", "WorkflowColor", "WorkflowCounts",
    "WorkflowDetail", "WorkflowEdge", "WorkflowGraph", "WorkflowIcon", "WorkflowId", "WorkflowMeta",
    "WorkflowNode", "WorkflowSummary", "WorkflowTemplateInfo", "WorkflowType", "WorkflowVersion",
    "WorkflowVersionInfo", "pr_url_from_issue", "ScorecardList", "ScorecardOut",
]
