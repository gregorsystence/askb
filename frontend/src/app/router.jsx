import { lazy, Suspense } from 'react'
import { createBrowserRouter, Navigate } from 'react-router-dom'
import { AppShell } from '../layouts/AppShell'
import { DashboardPage } from '../pages/DashboardPage'
import { DocumentsPage } from '../pages/DocumentsPage'
import { SuScheinePage } from '../pages/SuScheinePage'
import { DocumentsInvoicesPage } from '../pages/DocumentsInvoicesPage'
import { DocumentIntegrityPage } from '../pages/DocumentIntegrityPage'
import { CustomerContactsPage } from '../pages/CustomerContactsPage'
import { CustomersPage } from '../pages/CustomersPage'
import { DocumentsContractsPage } from '../pages/DocumentsContractsPage'
import { InboxPage } from '../pages/InboxPage'
import { LoginPage } from '../pages/LoginPage'
import { MandantsPage } from '../pages/MandantsPage'
import { NotFoundPage } from '../pages/NotFoundPage'
import { PlaceholderPage } from '../pages/PlaceholderPage'
import { SettingsPage } from '../pages/SettingsPage'
import { SharepointMigrationPage } from '../pages/SharepointMigrationPage'
import { SuppliersPage } from '../pages/SuppliersPage'
import { SubunternehmerPage } from '../pages/SubunternehmerPage'
import { ProtectedRoute } from './ProtectedRoute'

const LazyEmailImportWizardPage = lazy(() => import('../pages/EmailImportWizardPage').then((m) => ({ default: m.EmailImportWizardPage })))
const LazyMailboxPage = lazy(() => import('../pages/MailboxPage').then((m) => ({ default: m.MailboxPage })))
const LazySharepointImportWizardPage = lazy(() => import('../pages/SharepointImportWizardPage').then((m) => ({ default: m.SharepointImportWizardPage })))
const LazyBuchhaltungsbutlerSyncWizardPage = lazy(() => import('../pages/BuchhaltungsbutlerSyncWizardPage').then((m) => ({ default: m.BuchhaltungsbutlerSyncWizardPage })))
const LazyFinanzamtPage = lazy(() => import('../pages/FinanzamtPage').then((m) => ({ default: m.FinanzamtPage })))
const LazyZahlungenPage = lazy(() => import('../pages/ZahlungenPage').then((m) => ({ default: m.ZahlungenPage })))
const LazyPaymentsImportWizardPage = lazy(() => import('../pages/PaymentsImportWizardPage').then((m) => ({ default: m.PaymentsImportWizardPage })))
const LazyAbrechnungslaeufePage = lazy(() => import('../pages/AbrechnungslaeufePage').then((m) => ({ default: m.AbrechnungslaeufePage })))
const LazySettingsPathsPage = lazy(() => import('../pages/SettingsPathsPage').then((m) => ({ default: m.SettingsPathsPage })))
const LazySettingsHeuristicsPage = lazy(() => import('../pages/SettingsHeuristicsPage').then((m) => ({ default: m.SettingsHeuristicsPage })))

function withSuspense(Component) {
  return (
    <Suspense fallback={<div className="p-6 text-sm text-text-muted">Laden…</div>}>
      <Component />
    </Suspense>
  )
}

export const router = createBrowserRouter([
  { path: '/login', element: <LoginPage /> },
  {
    path: '/',
    element: (
      <ProtectedRoute>
        <AppShell />
      </ProtectedRoute>
    ),
    children: [
      { index: true, element: <Navigate to="/dashboard" replace /> },
      { path: 'dashboard', element: <DashboardPage /> },
      { path: 'mandanten', element: <MandantsPage /> },
      { path: 'kunden', element: <CustomersPage /> },
      { path: 'kunden/ansprechpartner', element: <CustomerContactsPage /> },
      { path: 'kunden/vertraege', element: <DocumentsContractsPage /> },
      {
        path: 'baustellen',
        element: (
          <PlaceholderPage
            title="Baustellen"
            phase="Phase 2"
            description="Liste, Detailseite und Zuordnung von Baustellen zu Kunden, mit eingesetzten Subunternehmern und abrechnungsrelevanten Stunden."
          />
        ),
      },
      { path: 'su', element: <SubunternehmerPage /> },
      { path: 'subunternehmer', element: <Navigate to="/su" replace /> },
      { path: 'lieferanten', element: <SuppliersPage /> },
      { path: 'dokumente', element: <DocumentsPage /> },
      { path: 'dokumente/suscheine', element: <SuScheinePage /> },
      { path: 'dokumente/rechnungen', element: <DocumentsInvoicesPage /> },
      { path: 'dokumente/integritaet', element: <DocumentIntegrityPage /> },
      {
        path: 'dokumente/rechnungen/buchhaltungsbutlerlist',
        element: <Navigate to="/finanzen/buchhaltungsbutler" replace />,
      },
      {
        path: 'dokumente/rechnungen/buchhaltungsbutlersync',
        element: <Navigate to="/finanzen/buchhaltungsbutler" replace />,
      },
      { path: 'finanzen', element: <Navigate to="/finanzen/zahlungen" replace /> },
      { path: 'finanzen/finanzamt', element: withSuspense(LazyFinanzamtPage) },
      { path: 'finanzen/zahlungen', element: withSuspense(LazyZahlungenPage) },
      { path: 'finanzen/zahlungen/import', element: <Navigate to="/inbox/payments-import" replace /> },
      { path: 'finanzen/buchhaltungsbutler', element: withSuspense(LazyBuchhaltungsbutlerSyncWizardPage) },
      { path: 'finanzen/buchhaltungsbutler/import', element: <Navigate to="/finanzen/buchhaltungsbutler#batch-sync" replace /> },
      { path: 'finanzen/abrechnungslaeufe', element: withSuspense(LazyAbrechnungslaeufePage) },
      { path: 'abrechnungslaeufe', element: <Navigate to="/finanzen/abrechnungslaeufe" replace /> },
      { path: 'dokumente/klassifizierung', element: withSuspense(LazyEmailImportWizardPage) },
      { path: 'inbox', element: <InboxPage /> },
      { path: 'inbox/sharepoint-import', element: withSuspense(LazySharepointImportWizardPage) },
      { path: 'inbox/email-import', element: withSuspense(LazyEmailImportWizardPage) },
      { path: 'inbox/payments-import', element: withSuspense(LazyPaymentsImportWizardPage) },
      { path: 'inbox/buchhaltungsbutler-import', element: <Navigate to="/finanzen/buchhaltungsbutler#batch-sync" replace /> },
      { path: 'inbox/sharepoint-migration', element: <SharepointMigrationPage /> },
      { path: 'mailbox', element: withSuspense(LazyMailboxPage) },
      { path: 'mailbox/thread/:threadKey', element: withSuspense(LazyMailboxPage) },
      { path: 'einstellungen', element: <SettingsPage /> },
      { path: 'einstellungen/pfade', element: withSuspense(LazySettingsPathsPage) },
      { path: 'einstellungen/heuristik', element: withSuspense(LazySettingsHeuristicsPage) },
    ],
  },
  { path: '*', element: <NotFoundPage /> },
])
