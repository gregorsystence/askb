export const NAV_ITEMS = [
  { to: '/dashboard', label: 'Dashboard', icon: 'dashboard' },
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
    label: 'Dokumente / Scheine',
    icon: 'documents',
    children: [
      { to: '/dokumente', label: 'Dokumente' },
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
  { to: '/einstellungen', label: 'Einstellungen', icon: 'settings' },
]
