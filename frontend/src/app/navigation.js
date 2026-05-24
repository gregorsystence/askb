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
      { to: '/dokumente/rechnungen/buchhaltungsbutlerlist', label: 'Buchhaltungsbutler' },
      { to: '/dokumente/klassifizierung', label: 'Klassifizierung' },
    ],
  },
  { to: '/abrechnungslaeufe', label: 'Abrechnungslaeufe', icon: 'billing' },
  { to: '/inbox', label: 'Import / Inbox', icon: 'inbox' },
  {
    to: '/mailbox',
    label: 'E-Mail-Postfach',
    icon: 'inbox',
    children: [
      { to: '/mailbox', label: 'Verlaeufe' },
    ],
  },
  { to: '/einstellungen', label: 'Einstellungen', icon: 'settings', children: [{ to: '/einstellungen/pfade', label: 'Pfade' }, { to: '/einstellungen/heuristik', label: 'Heuristik' }] },
]
