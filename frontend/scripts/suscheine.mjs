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
const suscheinePage = readFileSync(new URL('../src/pages/SuScheinePage.jsx', import.meta.url), 'utf8')
const overviewPage = readFileSync(new URL('../src/pages/DocumentsOverviewPage.jsx', import.meta.url), 'utf8')
const suscheineApi = readFileSync(new URL('../src/lib/suscheine.js', import.meta.url), 'utf8')

requireContains(router, "path: 'dokumente/suscheine'", 'router is missing /dokumente/suscheine route')
requireContains(router, 'SuScheinePage', 'router must mount SuScheinePage')
requireContains(router, 'DocumentsPage', 'router must mount Documents overview at /dokumente')
requireContains(nav, "to: '/dokumente/suscheine'", 'navigation is missing /dokumente/suscheine entry')
requireContains(nav, "to: '/dokumente'", 'navigation is missing /dokumente Gesamtliste entry')

requireContains(suscheineApi, "/documents/suscheine", 'suscheineApi must call /documents/suscheine')
requireContains(suscheinePage, 'suscheineApi.list', 'SuScheinePage must load suscheine list')
requireContains(suscheinePage, '.fileBlob(', 'SuScheinePage viewer must use bearer-auth blob loading')
requireContains(suscheinePage, 'Polnisch (OCR)', 'SuScheinePage must show Polish OCR block')
requireContains(suscheinePage, 'Deutsch (Übersetzung)', 'SuScheinePage must show German translation block')
requireNotContains(suscheinePage, 'documentsApi.list(', 'SuScheinePage must not use legacy documentsApi.list')
requireNotContains(suscheinePage, 'documentsApi.fileUrl(', 'SuScheinePage must not use token query iframe URL')

requireContains(overviewPage, 'documentsOverviewApi.list', 'DocumentsOverviewPage must use overview API')
requireContains(overviewPage, 'Gesamtliste', 'DocumentsOverviewPage title missing')

console.log('smoke:suscheine OK')
