export const NAV_ITEMS = [
  { to: '/dashboard', label: 'Dashboard', icon: 'dashboard' },
  { to: '/mandanten', label: 'Mandanten', icon: 'customers' },
  {
    to: '/kunden',
    label: 'Kunden',
    icon: 'customers',
    children: [
      { to: '/kunden', label: 'Firmen' },
      { to: '/kunden/ansprechpartner', label: 'Ansprechpartner' },
      { to: '/kunden/vertraege', label: 'Verträge' },
    ],
  },
  { to: '/baustellen', label: 'Baustellen', icon: 'sites' },
  { to: '/su', label: 'Subunternehmer', icon: 'contractors' },
  { to: '/lieferanten', label: 'Lieferanten', icon: 'suppliers' },
  {
    to: '/dokumente',
    label: 'Dokumente',
    icon: 'documents',
    children: [
      { to: '/dokumente', label: 'Gesamtliste' },
      { to: '/dokumente/suscheine', label: 'Nachweise SU' },
      { to: '/dokumente/rechnungen', label: 'Rechnungen' },
    ],
  },
  {
    to: '/finanzen',
    label: 'Finanzen / Steuer',
    icon: 'finanzen',
    children: [
      { to: '/finanzen/finanzamt', label: 'Finanzamt' },
      { to: '/finanzen/zahlungen', label: 'Zahlungen' },
      { to: '/finanzen/buchhaltungsbutler', label: 'Buchhaltungsbutler' },
      { to: '/finanzen/abrechnungslaeufe', label: 'Abrechnungsläufe' },
    ],
  },
  { to: '/inbox', label: 'Import / Inbox', icon: 'inbox' },
  {
    to: '/mailbox',
    label: 'E-Mail-Postfach',
    icon: 'inbox',
    children: [
      { to: '/mailbox', label: 'Verläufe' },
    ],
  },
  { to: '/einstellungen', label: 'Einstellungen', icon: 'settings', children: [{ to: '/einstellungen/pfade', label: 'Pfade' }, { to: '/einstellungen/heuristik', label: 'Heuristik' }] },
]
