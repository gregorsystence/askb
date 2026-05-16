import { createBrowserRouter, Navigate } from 'react-router-dom'
import { AppShell } from '../layouts/AppShell'
import { DashboardPage } from '../pages/DashboardPage'
import { DocumentsPage } from '../pages/DocumentsPage'
import { CustomerContactsPage } from '../pages/CustomerContactsPage'
import { CustomersPage } from '../pages/CustomersPage'
import { EmailImportWizardPage } from '../pages/EmailImportWizardPage'
import { InboxPage } from '../pages/InboxPage'
import { LoginPage } from '../pages/LoginPage'
import { MailboxPage } from '../pages/MailboxPage'
import { NotFoundPage } from '../pages/NotFoundPage'
import { PlaceholderPage } from '../pages/PlaceholderPage'
import { SettingsPage } from '../pages/SettingsPage'
import { SharepointMigrationPage } from '../pages/SharepointMigrationPage'
import { SharepointImportWizardPage } from '../pages/SharepointImportWizardPage'
import { SubunternehmerPage } from '../pages/SubunternehmerPage'
import { ProtectedRoute } from './ProtectedRoute'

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
      {
        path: 'kunden',
        element: <CustomersPage />,
      },
      {
        path: 'kunden/ansprechpartner',
        element: <CustomerContactsPage />,
      },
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
      {
        path: 'lieferanten',
        element: (
          <PlaceholderPage
            title="Lieferanten"
            phase="Phase 2"
            description="Verwaltung von nicht-operativen Rechnungsausstellern (Materiallieferanten, Onlineshops, Tools, Hosting)."
          />
        ),
      },
      {
        path: 'dokumente',
        element: <DocumentsPage />,
      },
      {
        path: 'dokumente/klassifizierung',
        element: <EmailImportWizardPage />,
      },
      {
        path: 'abrechnungslaeufe',
        element: (
          <PlaceholderPage
            title="Abrechnungslaeufe"
            phase="Phase 4"
            description="Monatliche Abrechnungslaeufe je Kunde: Kundenstunden importieren, Subunternehmerrechnungen zuordnen, Matching, Freigabe, DOCX-Rechnung."
          />
        ),
      },
      {
        path: 'inbox',
        element: <InboxPage />,
      },
      {
        path: 'inbox/sharepoint-import',
        element: <SharepointImportWizardPage />,
      },
      {
        path: 'inbox/email-import',
        element: <EmailImportWizardPage />,
      },
      {
        path: 'inbox/sharepoint-migration',
        element: <SharepointMigrationPage />,
      },
      {
        path: 'mailbox',
        element: <MailboxPage />,
      },
      {
        path: 'mailbox/thread/:threadKey',
        element: <MailboxPage />,
      },
      { path: 'einstellungen', element: <SettingsPage /> },
    ],
  },
  { path: '*', element: <NotFoundPage /> },
])
