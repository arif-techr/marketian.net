import { buttonVariants } from "@/components/ui/button";
import { LogoMark } from "@/components/shared/logo";

/**
 * A plain link: the route handler redirects to the Marketian account, so no client code is
 * involved. `divider` is the "or" line under the button; leave it out when another sign-in
 * button follows.
 */
export function MarketianButton({ label, divider, next }: { label: string; divider?: string; next?: string }) {
  const href = next ? `/api/auth/marketian/start?next=${encodeURIComponent(next)}` : "/api/auth/marketian/start";
  return (
    <div className={divider ? "mb-6" : "mb-3"}>
      <a href={href} className={buttonVariants({ variant: "outline", className: "w-full" })}>
        <LogoMark className="size-4" />
        {label}
      </a>
      {divider && (
        <div className="mt-6 flex items-center gap-3 text-xs text-muted-foreground">
          <span className="h-px flex-1 bg-border" />
          {divider}
          <span className="h-px flex-1 bg-border" />
        </div>
      )}
    </div>
  );
}
