export type AppTab = "home" | "catalog" | "cart" | "profile";

interface BottomNavigationProps {
  activeTab: AppTab;
  onSelect: (tab: AppTab) => void;
}

const tabs: Array<{ id: AppTab; label: string; glyph: string }> = [
  { id: "home", label: "Главная", glyph: "⌂" },
  { id: "catalog", label: "Каталог", glyph: "✧" },
  { id: "cart", label: "Корзина", glyph: "♧" },
  { id: "profile", label: "Профиль", glyph: "○" },
];

export function BottomNavigation({ activeTab, onSelect }: BottomNavigationProps) {
  return (
    <nav aria-label="Основная навигация" className="bottom-navigation">
      {tabs.map((tab) => (
        <button
          aria-current={activeTab === tab.id ? "page" : undefined}
          className={`bottom-navigation__item${activeTab === tab.id ? " is-active" : ""}`}
          key={tab.id}
          onClick={() => onSelect(tab.id)}
          type="button"
        >
          <span aria-hidden="true" className="bottom-navigation__glyph">
            {tab.glyph}
          </span>
          <span>{tab.label}</span>
        </button>
      ))}
    </nav>
  );
}
