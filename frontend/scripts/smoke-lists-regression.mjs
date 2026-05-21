import { readFileSync } from 'node:fs'

function requireContains(text, needle, message) {
  if (!text.includes(needle)) {
    throw new Error(message)
  }
}

function requireNotContains(text, needle, message) {
  if (text.includes(needle)) {
    throw new Error(message)
  }
}

const router = readFileSync(new URL('../src/app/router.jsx', import.meta.url), 'utf8')
const nav = readFileSync(new URL('../src/app/navigation.js', import.meta.url), 'utf8')
const subPage = readFileSync(new URL('../src/pages/SubunternehmerPage.jsx', import.meta.url), 'utf8')
const overviewPage = readFileSync(new URL('../src/pages/DocumentsOverviewPage.jsx', import.meta.url), 'utf8')
const wizardPage = readFileSync(new URL('../src/pages/SharepointImportWizardPage.jsx', import.meta.url), 'utf8')

requireContains(router, "path: 'su'", 'router is missing /su route')
requireContains(router, "path: 'dokumente'", 'router is missing /dokumente route')
requireContains(router, "path: 'dokumente/suscheine'", 'router is missing /dokumente/suscheine route')
requireContains(router, "path: 'dokumente/klassifizierung'", 'router is missing /dokumente/klassifizierung route')

requireContains(nav, "to: '/su'", 'navigation is missing /su entry')
requireContains(nav, "to: '/dokumente'", 'navigation is missing /dokumente entry')
requireContains(nav, "to: '/dokumente/suscheine'", 'navigation is missing /dokumente/suscheine entry')
requireContains(nav, "to: '/dokumente/klassifizierung'", 'navigation is missing /dokumente/klassifizierung entry')

requireNotContains(subPage, 'PlaceholderPage', 'SubunternehmerPage regressed to PlaceholderPage')
requireContains(subPage, 'contractorsApi.list', 'SubunternehmerPage no longer loads contractors list')
requireContains(subPage, 'documentsApi.list', 'SubunternehmerPage no longer loads contractor documents')
requireContains(subPage, 'documentsApi.fileUrl(', 'Subunternehmer viewer must use path-based document file URL')
requireContains(subPage, 'documentsApi.invoiceFileUrl(', 'Subunternehmer viewer must use path-based invoice file URL')
requireNotContains(subPage, 'invoiceFileBlob(', 'Subunternehmer viewer must not load invoice files via blob API')
requireNotContains(subPage, 'URL.createObjectURL', 'Subunternehmer viewer must not use blob object URLs')

requireContains(overviewPage, 'documentsOverviewApi.list', 'Documents overview must load overview API')
requireNotContains(overviewPage, 'emailStageApi', 'Documents overview must not depend on mail-stage API')

requireContains(wizardPage, 'function readJobQueue(jobState)', 'Wizard must define queue compatibility reader')
requireContains(wizardPage, 'jobState.queue || jobState.contractors || []', 'Wizard queue reader must support queue and contractors keys')
requireContains(wizardPage, 'const queueContractors = readJobQueue(job)', 'Wizard must render table rows from compatibility queue')
requireContains(wizardPage, 'Keine Contractors in der Queue.', 'Wizard queue empty-state message missing')

console.log('smoke:lists OK')
