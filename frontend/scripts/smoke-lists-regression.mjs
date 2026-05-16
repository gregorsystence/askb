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
const docsPage = readFileSync(new URL('../src/pages/DocumentsPage.jsx', import.meta.url), 'utf8')
const wizardPage = readFileSync(new URL('../src/pages/SharepointImportWizardPage.jsx', import.meta.url), 'utf8')

requireContains(router, "path: 'su'", 'router is missing /su route')
requireContains(router, "path: 'dokumente'", 'router is missing /dokumente route')
requireContains(router, "path: 'dokumente/klassifizierung'", 'router is missing /dokumente/klassifizierung route')

requireContains(nav, "to: '/su'", 'navigation is missing /su entry')
requireContains(nav, "to: '/dokumente'", 'navigation is missing /dokumente entry')
requireContains(nav, "to: '/dokumente/klassifizierung'", 'navigation is missing /dokumente/klassifizierung entry')

requireNotContains(subPage, 'PlaceholderPage', 'SubunternehmerPage regressed to PlaceholderPage')
requireNotContains(docsPage, 'PlaceholderPage', 'DocumentsPage regressed to PlaceholderPage')
requireContains(subPage, 'contractorsApi.list', 'SubunternehmerPage no longer loads contractors list')
requireContains(subPage, 'documentsApi.list', 'SubunternehmerPage no longer loads contractor documents')
requireContains(subPage, '.fileBlob(', 'Subunternehmer viewer no longer uses bearer-auth blob loading')
requireContains(docsPage, 'documentsApi.list', 'DocumentsPage no longer loads documents list')
requireContains(docsPage, '.fileBlob(', 'DocumentsPage viewer no longer uses bearer-auth blob loading')
requireContains(docsPage, 'Polnisch (OCR)', 'DocumentsPage viewer no longer shows Polish text block')
requireContains(docsPage, 'Deutsch (Übersetzung)', 'DocumentsPage viewer no longer shows German translation block')
requireNotContains(docsPage, '<th className="px-2 py-2 text-left">Text (PL)</th>', 'DocumentsPage still renders Polish text table column')
requireNotContains(docsPage, '<th className="px-2 py-2 text-left">Übersetzung (DE)</th>', 'DocumentsPage still renders German translation table column')
requireNotContains(docsPage, 'documentsApi.fileUrl(', 'DocumentsPage should not use token query iframe URL')
requireNotContains(subPage, 'documentsApi.fileUrl(', 'SubunternehmerPage should not use token query iframe URL')
requireNotContains(docsPage, 'emailStageApi', 'DocumentsPage must not depend on mail-stage API')
requireContains(wizardPage, 'function readJobQueue(jobState)', 'Wizard must define queue compatibility reader')
requireContains(wizardPage, 'jobState.queue || jobState.contractors || []', 'Wizard queue reader must support queue and contractors keys')
requireContains(wizardPage, 'const queueContractors = readJobQueue(job)', 'Wizard must render table rows from compatibility queue')
requireContains(wizardPage, 'Keine Contractors in der Queue.', 'Wizard queue empty-state message missing')

console.log('smoke:lists OK')
