interface BrandHeaderProps {
  brandName: string;
}

export function BrandHeader({ brandName }: BrandHeaderProps) {
  return (
    <header className="site-header">
      <div className="brand-lockup" aria-label={`${brandName}, Guzel Desserts`}>
        <span className="brand-lockup__monogram" aria-hidden="true">
          M
        </span>
        <span className="brand-lockup__wordmark">
          <span className="brand-lockup__name">MACARON</span>
          <span className="brand-lockup__signature">Guzel Desserts</span>
        </span>
      </div>
      <p className="site-header__note">Авторская кондитерская</p>
    </header>
  );
}
