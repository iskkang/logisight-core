import { createFileRoute } from "@tanstack/react-router";
import type {} from "@tanstack/react-start";

import { supabasePublicServer } from "@/integrations/supabase/public.server";
import { SITE_URL as BASE_URL } from "@/lib/seo";

// 사이트맵에 싣는 기사 상한. 아래 주석의 이유로 "최신 N건" 만 싣는다.
const ARTICLE_SITEMAP_LIMIT = 50;

interface SitemapEntry {
  path: string;
  lastmod?: string;
  changefreq?:
    | "always"
    | "hourly"
    | "daily"
    | "weekly"
    | "monthly"
    | "yearly"
    | "never";
  priority?: string;
}

export const Route = createFileRoute("/sitemap.xml")({
  server: {
    handlers: {
      GET: async () => {
        // ■ 리다이렉트 라우트는 넣지 않는다 ★
        // /briefing 과 /eurasia 가 들어 있었는데 둘 다 다른 경로로 리다이렉트하는 라우트다.
        // sitemap 은 "정본 URL 목록"이라 리다이렉트 URL 을 싣는 건 규격 위반이고,
        // 크롤러에 매번 한 홉을 더 태운다. 페이지는 그대로 두고 목록에서만 뺀다.
        //
        // ■ /asia 는 넣지 않는다
        // noindex 부록이다. noindex 페이지를 sitemap 에 올리면 서로 반대말을 하는 셈이다.
        const entries: SitemapEntry[] = [
          { path: "/", changefreq: "daily", priority: "1.0" },
          { path: "/news", changefreq: "daily", priority: "0.9" },
          { path: "/rates", changefreq: "daily", priority: "0.9" },
          { path: "/reports", changefreq: "weekly", priority: "0.9" },
          { path: "/dashboard", changefreq: "daily", priority: "0.9" },
          { path: "/trade", changefreq: "weekly", priority: "0.8" },
          // HS 분류·EU 관세·한-EU FTA 원산지 판정 도구. 내용은 정적이라 갱신 빈도는
          // 낮게 잡지만, 검색 의도("HS 코드 조회", "EU 관세율")가 뚜렷해 우선순위는 높다.
          { path: "/customs", changefreq: "monthly", priority: "0.8" },
          { path: "/forecasts", changefreq: "weekly", priority: "0.8" },
          { path: "/industries", changefreq: "weekly", priority: "0.8" },
          { path: "/climate", changefreq: "daily", priority: "0.8" },
          { path: "/port-risk", changefreq: "daily", priority: "0.8" },
          { path: "/rail/americas", changefreq: "weekly", priority: "0.7" },
          { path: "/rail/eurasia", changefreq: "weekly", priority: "0.7" },
          { path: "/index1520/routes", changefreq: "weekly", priority: "0.6" },
          { path: "/about", changefreq: "monthly", priority: "0.5" },
          { path: "/methodology", changefreq: "monthly", priority: "0.5" },
          { path: "/faq", changefreq: "monthly", priority: "0.5" },
          // "FEU 뜻"·"SCFI란" 같은 검색어 대상. 내용이 정적이라 갱신 빈도는 낮게 잡는다.
          { path: "/glossary", changefreq: "monthly", priority: "0.6" },
          { path: "/privacy", changefreq: "yearly", priority: "0.3" },
        ];

        // ■ lang="ko" 로 반드시 거른다 ★
        // maritime_news 는 한국·일본판이 공유한다. lang 필터가 없을 때 조건에 5,791건이
        // 걸려 상위 500건 안에 한국 기사가 151건뿐이었다(ja 139·en 172·es 15·ru 23).
        // 한국 기사 776건 중 625건이 사이트맵에서 빠지고, 그 자리를 logisight.net 에서는
        // 색인될 이유가 없는 타언어 기사가 차지하고 있었다. 상한을 50건으로 줄인 지금은
        // 더 치명적이다 — 필터가 없으면 그 50건 대부분이 타언어 기사가 된다.
        //
        // ■ 조건은 /news 목록(news.functions.ts)과 같게 맞춘다
        // 사이트맵은 "우리가 링크하는 페이지 목록"이어야 한다. 목록에서 빼는 daily_card·
        // 본문 없는 외부 기사를 사이트맵에만 실으면, 어디서도 링크되지 않는 고아 URL과
        // 원문으로 리다이렉트되는 URL(article.$slug.tsx 의 redirect)을 크롤러에 신고하게 된다.
        //
        // ■ 기사는 최신 50건만 싣는다 ★
        // (2026-12) Search Console(sc-domain:logisight.net) 은 전체 2,281 URL 중 색인 50건,
        // 나머지 2,231건을 미색인으로 잡고 있었다(발견됨 1,616 · 크롤링됨·미색인 604).
        // 3개월 클릭 2회·노출 55회. 그런데 사이트맵 1,108건 중 1,000건이 /article 이었다 —
        // 크롤 한도를 신디케이션 기사가 거의 다 쓰고, 수익을 만드는 /dashboard·/rates·
        // /reports·/customs 가 뒤로 밀렸다. 사이트맵은 "색인 우선순위 목록"으로 쓴다.
        // 지난 기사는 /news 목록과 카테고리 탭에서 계속 도달 가능하므로 링크가 끊기지 않는다.
        try {
          const { data } = await supabasePublicServer
            .from("maritime_news")
            .select("id,slug,published_at")
            .eq("lang", "ko")
            .or("agent_type.is.null,agent_type.neq.daily_card")
            .or("agent_type.neq.external,and(content.not.is.null,content.neq.)")
            .like("url", "http%")
            .order("published_at", { ascending: false, nullsFirst: false })
            .limit(ARTICLE_SITEMAP_LIMIT);
          for (const row of data ?? []) {
            const param =
              row.slug && row.slug.length > 0 ? row.slug : String(row.id);
            entries.push({
              // sitemap 규격상 <loc>는 percent-인코딩 필수 — 원시 한글이면 크롤러가 잘못 fetch한다
              path: `/article/${encodeURIComponent(param)}`,
              lastmod: row.published_at ?? undefined,
              changefreq: "monthly",
              priority: "0.6",
            });
          }
        } catch {
          // ignore — still emit core routes
        }

        // ■ /news 페이지네이션·카테고리 필터 URL 은 싣지 않는다 ★
        // (2026-12 정리) /news?page=2..25 와 /news?cat=…&page=N 이 사이트맵에 52건 있었다.
        // 전부 같은 목록의 다른 화면 상태일 뿐 별도 문서가 아니고, 실제로 색인된 것은 /news
        // 하나였다. 크롤러는 이런 URL 을 중복으로 판정하면서 크롤 한도만 나눠 쓴다.
        // 목록은 /news 한 장으로 두고, 각 페이지는 사이트 안 링크로 크롤러가 따라가게 둔다.

        // 월간 리포트 영구링크. 카탈로그 페이지(/reports)만 실려 있어서 개별 호가 색인되지 않았다.
        // 라우트 파라미터는 period_start 의 연월(/reports/monthly/2026-08).
        // lang=ko 로 거른다 —— reports 테이블은 일본판과 공유한다.
        try {
          const { data } = await supabasePublicServer
            .from("reports")
            .select("period_start,published_at")
            .eq("lang", "ko")
            .eq("type", "monthly")
            .order("period_start", { ascending: false })
            .limit(200);
          for (const row of data ?? []) {
            const param = row.period_start?.slice(0, 7);
            if (!param) continue; // 파라미터를 못 만들면 링크를 지어내지 않는다
            entries.push({
              path: `/reports/monthly/${param}`,
              lastmod: row.published_at ?? undefined,
              changefreq: "monthly",
              priority: "0.7",
            });
          }
        } catch {
          // ignore — still emit core routes
        }

        // 주간 리포트는 weekly_briefings 에서 뽑는다 ★
        // reports.iso_week("2026-W39")를 파라미터로 쓰고 있었지만 /reports/weekly/$week 는
        // weekly_briefings.week_of(날짜)를 조회한다(briefing.functions.ts 의 정규식도 YYYY-MM-DD).
        // 그래서 사이트맵의 주간 URL 전부가 500 이었다. /reports 목록이 링크하는 것과 같은
        // 테이블에서 뽑아야 사이트맵 URL 과 실제 페이지가 어긋나지 않는다.
        try {
          const { data } = await supabasePublicServer
            .from("weekly_briefings")
            .select("week_of,published_at")
            .order("week_of", { ascending: false })
            .limit(200);
          for (const row of data ?? []) {
            if (!row.week_of) continue;
            entries.push({
              path: `/reports/weekly/${row.week_of}`,
              lastmod: row.published_at ?? undefined,
              changefreq: "monthly",
              priority: "0.7",
            });
          }
        } catch {
          // ignore — still emit core routes
        }

        // <loc> 는 XML 이라 & 를 escape 해야 한다 ★
        // 쿼리 파라미터가 붙은 URL 이 다시 들어오더라도 raw & 를 내보내면 사이트맵 전체가
        // XML 파싱 실패로 거부된다.
        const xmlEscape = (v: string) =>
          v
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&apos;");

        const urls = entries.map((e) =>
          [
            `  <url>`,
            `    <loc>${xmlEscape(`${BASE_URL}${e.path}`)}</loc>`,
            e.lastmod ? `    <lastmod>${e.lastmod}</lastmod>` : null,
            e.changefreq ? `    <changefreq>${e.changefreq}</changefreq>` : null,
            e.priority ? `    <priority>${e.priority}</priority>` : null,
            `  </url>`,
          ]
            .filter(Boolean)
            .join("\n"),
        );

        const xml = [
          `<?xml version="1.0" encoding="UTF-8"?>`,
          `<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">`,
          ...urls,
          `</urlset>`,
        ].join("\n");

        return new Response(xml, {
          headers: {
            "Content-Type": "application/xml",
            "Cache-Control": "public, max-age=3600",
          },
        });
      },
    },
  },
});