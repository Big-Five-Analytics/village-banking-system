/**
 * All interface icons come from here: one outline set (Lucide, ISC licence) with one stroke weight,
 * so every screen looks consistent. Icons are decorative (aria-hidden); the button or link they sit in
 * carries the accessible name.
 */
import {
  ArrowLeft, Bell, CalendarClock, CalendarCheck, Check, ChevronRight, ClipboardCheck, CreditCard, Eye, EyeOff,
  FileText, Flag, HandCoins, House, KeyRound, Landmark, LogOut, Megaphone, MessageCircle, Moon, NotebookPen,
  PiggyBank, Plus, Scale, SendHorizontal, Settings, ShieldExclamationPoint, Smartphone, Sun, Ticket, UserPlus, Users,
  Wallet, WifiOff, X, type LucideIcon,
} from 'lucide-react'

export const STROKE = 1.75

export function Icon({ icon: Glyph, size = 22, className }: { icon: LucideIcon; size?: number; className?: string }) {
  return <Glyph size={size} strokeWidth={STROKE} aria-hidden focusable={false} className={className ? `ui-icon ${className}` : 'ui-icon'} />
}

export const Icons = {
  back: ArrowLeft,
  bell: Bell,
  settings: Settings,
  chevron: ChevronRight,
  home: House,
  pay: Wallet,
  chat: MessageCircle,
  members: Users,
  join: Ticket,
  add: Plus,
  invite: UserPlus,
  send: SendHorizontal,
  report: Flag,
  hide: EyeOff,
  restore: Eye,
  announcement: Megaphone,
  signOut: LogOut,
  offline: WifiOff,
  manage: ClipboardCheck,
  verify: Check,
  reject: X,
  loan: HandCoins,
  rules: Scale,
  cycle: CalendarCheck,
  shareout: PiggyBank,
  ledger: Landmark,
  receipt: FileText,
  declare: NotebookPen,
  phone: Smartphone,
  light: Sun,
  dark: Moon,
} satisfies Record<string, LucideIcon>

/** One icon per notification category (apps/notifications/models.py Category). */
export const CATEGORY_ICONS: Record<string, LucideIcon> = {
  account: KeyRound,
  membership: Users,
  contribution: CalendarClock,
  payment: CreditCard,
  loan: HandCoins,
  shareout: PiggyBank,
  announcement: Megaphone,
  moderation: ShieldExclamationPoint,
  chat: MessageCircle,
}
