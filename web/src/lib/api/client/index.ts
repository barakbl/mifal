// SHARED CONTRACT — thin typed fetch client. Query keys: see `qk` below. Phase 3: repo-scoped calls take `repo` first.
//
// One module per feature, so tickets of different features do not edit the same file. Import every name from
// `@/lib/api/client`; a call or key is added in its feature's module, and this file changes only for a new module.
import { brainApi, brainKeys } from './brain'
import { challengerApi, challengerKeys } from './challenger'
import { dailiesApi, dailiesKeys } from './dailies'
import { dashboardApi, dashboardKeys } from './dashboard'
import { designApi, designKeys } from './design'
import { followUpsApi, followUpsKeys } from './followUps'
import { ideasApi, ideasKeys } from './ideas'
import { labApi, labKeys } from './lab'
import { managerApi, managerKeys } from './manager'
import { mergeApi, mergeKeys } from './merge'
import { netsApi, netsKeys } from './nets'
import { prodApi, prodKeys } from './prod'
import { reposApi, reposKeys } from './repos'
import { runsApi, runsKeys } from './runs'
import { sandboxesApi, sandboxesKeys } from './sandboxes'
import { settingsApi, settingsKeys } from './settings'
import { skillsApi, skillsKeys } from './skills'
import { ticketsApi, ticketsKeys } from './tickets'
import { modelMoveApi, modelMoveKeys } from './modelMove'
import { tipPostmortemApi, tipPostmortemKeys } from './tipPostmortem'
import { togglesApi, togglesKeys } from './toggles'
import { triageApi, triageKeys } from './triage'
import { umbrellaApi, umbrellaKeys } from './umbrella'
import { workflowsApi, workflowsKeys } from './workflows'

export { EVENTS_URL, HttpError } from './http'
export { dailyEventsUrl } from './dailies'
export { acceptanceShotUrl, designUrl, shotUrl } from './design'

export const api = {
  ...brainApi,
  ...challengerApi,
  ...dailiesApi,
  ...dashboardApi,
  ...designApi,
  ...followUpsApi,
  ...ideasApi,
  ...labApi,
  ...managerApi,
  ...mergeApi,
  ...netsApi,
  ...prodApi,
  ...reposApi,
  ...runsApi,
  ...sandboxesApi,
  ...settingsApi,
  ...skillsApi,
  ...ticketsApi,
  ...tipPostmortemApi,
  ...modelMoveApi,
  ...togglesApi,
  ...triageApi,
  ...umbrellaApi,
  ...workflowsApi,
}

/**
 * Query keys. Every repo-scoped key starts with `['repo', repo]` so one repo's data can be invalidated (or
 * dropped) as a prefix. Global keys never start with 'repo'.
 */
export const qk = {
  ...brainKeys,
  ...challengerKeys,
  ...dailiesKeys,
  ...dashboardKeys,
  ...designKeys,
  ...followUpsKeys,
  ...ideasKeys,
  ...labKeys,
  ...managerKeys,
  ...mergeKeys,
  ...netsKeys,
  ...prodKeys,
  ...reposKeys,
  ...runsKeys,
  ...sandboxesKeys,
  ...settingsKeys,
  ...skillsKeys,
  ...ticketsKeys,
  ...tipPostmortemKeys,
  ...modelMoveKeys,
  ...togglesKeys,
  ...triageKeys,
  ...umbrellaKeys,
  ...workflowsKeys,
}
