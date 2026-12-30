import { ArrowLeft, ArrowRight } from "lucide-react";
import { type Ref } from "react";
import { Link, useLocation } from "react-router-dom";
import { navigateWithFreshRelease } from "./AppUpdateReloader";
import type { ActivityId } from "../lib/api";

const games: Array<{ id: ActivityId; href: string; label: string }> = [
  { id: "wordle", href: "/wordle", label: "Wordle" },
  { id: "quiz", href: "/quiz", label: "Daily Quiz" },
  { id: "challenge", href: "/challenge", label: "Name as Many" },
];

export function GameNavigation({ navRef }: { navRef?: Ref<HTMLElement> }) {
  const { pathname } = useLocation();
  const index = games.findIndex(game => game.href === pathname);
  if (index < 0) return null;
  const previous = games[(index - 1 + games.length) % games.length];
  const next = games[(index + 1) % games.length];
  return <nav ref={navRef} aria-label="Game navigation" className="game-navigation fixed inset-x-0 bottom-0 z-1000">
    <Link to={previous.href} onClick={event => navigateWithFreshRelease(event, previous.href)} aria-label={`Previous game: ${previous.label}`} className="game-navigation__link saints-focus"><ArrowLeft aria-hidden="true" className="h-4 w-4 shrink-0"/><span>{previous.label}</span></Link>
    <span className="game-navigation__divider" aria-hidden="true" />
    <Link to={next.href} onClick={event => navigateWithFreshRelease(event, next.href)} aria-label={`Next game: ${next.label}`} className="game-navigation__link saints-focus"><span>{next.label}</span><ArrowRight aria-hidden="true" className="h-4 w-4 shrink-0"/></Link>
  </nav>;
}
