import { useEffect, useMemo, useRef } from 'react';
// 按需註冊（O7）：只用 treemap＋tooltip＋canvas renderer，取代全量 import（bundle -60%）
import { init, use } from 'echarts/core';
import { TreemapChart } from 'echarts/charts';
import { TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { Latest, Watchlist } from '../types';
import { fmtPct } from '../format';

use([TreemapChart, TooltipComponent, CanvasRenderer]);

/** 漲跌顏色（台股慣例：漲紅跌綠；無值灰色「待補」）。 */
function colorFor(pct: number | null): string {
  if (pct == null) return '#bdbdbd';
  const cap = Math.min(Math.abs(pct) / 3, 1) * 0.85;
  if (pct > 0) return `rgba(198, 40, 40, ${0.25 + cap * 0.75})`;
  if (pct < 0) return `rgba(46, 125, 50, ${0.25 + cap * 0.75})`;
  return '#f5f5f5';
}

interface Props {
  latest: Latest | null;
  watchlist: Watchlist | null;
  ups: number;
  downs: number;
  flats: number;
  onPickTheme: (themeId: string) => void;
}

export default function Overview({ latest, watchlist, ups, downs, flats, onPickTheme }: Props) {
  const chartRef = useRef<HTMLDivElement>(null);
  const latestRef = useRef(latest);
  latestRef.current = latest;  // tooltip 隨輪詢更新，而不重建圖表
  const themes = useMemo(() => new Map((latest?.themes ?? []).map((t) => [t.id, t])), [latest]);

  useEffect(() => {
    if (!chartRef.current || !watchlist || themes.size === 0) return;
    const chart = init(chartRef.current);
    const data = watchlist.categories.map((cat) => ({
      name: `${cat.name}（${cat.role === 'core' ? '核心' : '衛星'}）`,
      itemStyle: { color: 'rgba(0,0,0,0.04)' },
      children: cat.themes.map((tid) => {
        const t = themes.get(tid);
        const pct = t?.avg_change_pct ?? null;
        return {
          id: tid,
          name: `${t?.name ?? tid}\n${t ? fmtPct(t.avg_change_pct) : '待補'}`,
          value: t?.member_count ?? 1,
          itemStyle: { color: colorFor(pct) },
          label: { color: pct != null && Math.abs(pct) > 1.8 ? '#fff' : '#263238' },
        };
      }),
    }));
    chart.setOption({
      tooltip: {
        confine: true,  // 手機上提示框不可超出畫面
        formatter: (p: { data: { id?: string } }) => {
          const t = p.data?.id ? themes.get(p.data.id) : null;
          if (!t) return '';
          const vol = Object.values(latestRef.current?.quotes ?? {})
            .filter((q) => (q.themes ?? []).includes(t.id))
            .reduce((s, q) => s + (q.cum_volume_lots ?? 0), 0);
          return `<b>${t.name}</b><br/>平均漲跌 ${fmtPct(t.avg_change_pct)}` +
            `<br/>上漲 ${t.advancers}／下跌 ${t.decliners}／共 ${t.member_count} 檔` +
            `<br/>成交量合計 ${vol.toLocaleString()} 張` +
            `<br/><span style="color:#888">${t.driver}</span>`;
        },
      },
      series: [{
        type: 'treemap',
        roam: false,
        nodeClick: false,
        breadcrumb: { show: false },
        top: 8, bottom: 8, left: 8, right: 8,
        label: { show: true, formatter: (p: { name: string }) => p.name, fontSize: 13, fontWeight: 600, overflow: 'break' },
        upperLabel: { show: true, height: 22, color: '#546e7a' },
        itemStyle: { borderColor: '#fff', borderWidth: 2, gapWidth: 2 },
        data,
      }],
    });
    chart.on('click', (p: unknown) => {
      const id = (p as { data?: { id?: string } }).data?.id;
      if (id) onPickTheme(id);
    });
    const onResize = () => chart.resize();
    window.addEventListener('resize', onResize);
    return () => {
      window.removeEventListener('resize', onResize);
      chart.dispose();
    };
  }, [watchlist, themes, onPickTheme]);

  const priced = (latest?.themes ?? []).filter((t) => t.avg_change_pct != null).length;

  return (
    <section>
      <div className="stat-row four">
        <div className="stat up-bg"><div className="num">{ups}</div><div>上漲</div></div>
        <div className="stat down-bg"><div className="num">{downs}</div><div>下跌</div></div>
        <div className="stat"><div className="num">{flats}</div><div>平盤／待補</div></div>
        <div className="stat"><div className="num">{priced}/15</div><div>有報價題材</div></div>
        <div className="stat wide">
          大小＝題材檔數，顏色＝平均漲跌幅（紅漲綠跌）。點題材卡片可到觀察清單篩選。
        </div>
      </div>
      <div ref={chartRef} className="treemap" />
    </section>
  );
}
