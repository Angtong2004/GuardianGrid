/**
 * src/components/BottomNav.jsx
 *
 * Shared bottom navigation bar — rendered on all 4 main pages.
 * Keeps nav in sync across pages without duplication.
 */

import { useNavigate, useLocation } from "react-router-dom";

const TABS = [
  { label: "Home",      emoji: "🏠",  path: "/"          },
  { label: "Safe Walk", emoji: "🚶",  path: "/safewalk"  },
  { label: "Haven",     emoji: "🏪",  path: "/haven"     },
  { label: "Profile",   emoji: "👤",  path: "/profile"   },
];

export default function BottomNav() {
  const navigate  = useNavigate();
  const { pathname } = useLocation();

  return (
    <nav className="sticky bottom-0 bg-gg-bg2 border-t border-gg-border flex py-3 z-10">
      {TABS.map(({ label, emoji, path }) => {
        // "/" is exact-matched so it doesn't highlight on every page
        const active = path === "/" ? pathname === "/" : pathname.startsWith(path);
        return (
          <button
            key={path}
            onClick={() => navigate(path)}
            className={`flex-1 flex flex-col items-center gap-1 text-xs py-1 transition-colors
              ${active ? "text-gg-red" : "text-gray-500 hover:text-gray-300"}`}
          >
            <span className="text-lg leading-none">{emoji}</span>
            <span>{label}</span>
          </button>
        );
      })}
    </nav>
  );
}
