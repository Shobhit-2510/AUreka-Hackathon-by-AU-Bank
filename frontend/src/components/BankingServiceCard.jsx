import React from 'react';
import {
  ArrowLeftRight,
  BadgePercent,
  CalendarClock,
  ChartNoAxesCombined,
  ClipboardCheck,
  CreditCard,
  FilePenLine,
  HandCoins,
  Headset,
  Landmark,
  PiggyBank,
  ShieldCheck,
  Smartphone,
  Wallet,
} from 'lucide-react';

const SERVICE_ICON_MAP = {
  Landmark,
  PiggyBank,
  CalendarClock,
  Wallet,
  ClipboardCheck,
  HandCoins,
  CreditCard,
  ChartNoAxesCombined,
  Smartphone,
  ShieldCheck,
  ArrowLeftRight,
  Headset,
  FilePenLine,
  BadgePercent,
};

/**
 * Compact, accessible banking service card displayed on the AUra Services Home Dashboard.
 */
export default function BankingServiceCard({ service, onSelect }) {
  const IconComponent = SERVICE_ICON_MAP[service.icon] || Landmark;

  return (
    <button
      type="button"
      className="aura-svc-card"
      data-service-id={service.id}
      aria-label={`${service.displayTitle} - ${service.displayDescription}`}
      onClick={() => onSelect(service)}
    >
      <span className="aura-svc-card__icon" aria-hidden="true">
        <IconComponent size={19} strokeWidth={2} />
      </span>
      <span className="aura-svc-card__label">{service.displayTitle}</span>
    </button>
  );
}
