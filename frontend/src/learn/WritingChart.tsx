import { useEffect, useRef } from 'react';
import type { ChartCheck, WritingChart as Chart } from '../api/writingCharts';
import { useTheme } from '../design-system/ThemeProvider';

const palettes = {
  noir: ['#e4bb78', '#76cdb7', '#cbb0ef'],
  premium: ['#98631d', '#28756e', '#785b9e'],
};

function drawChart(canvas: HTMLCanvasElement, chart: Chart, colors: string[]) {
  const context = canvas.getContext('2d');
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!context || !width || !height) return;
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  context.scale(scale, scale);
  const style = getComputedStyle(canvas);
  const text = style.color;
  const grid = style.borderColor;
  const max = Math.max(...chart.series.flatMap(item => item.values));
  const interval = Math.max(5, Math.ceil(max / 20) * 5);
  const upper = interval * 4;
  const left = 34, top = 13, bottom = height - 30;
  const plotWidth = width - left - 9;
  const step = plotWidth / chart.categories.length;
  const x = (index: number) => left + step * (index + .5);
  const y = (value: number) => bottom - (bottom - top) * value / upper;
  context.font = '11px system-ui, sans-serif';
  for (let tick = 0; tick <= upper; tick += interval) {
    context.strokeStyle = grid;
    context.beginPath();
    context.moveTo(left, y(tick));
    context.lineTo(width - 9, y(tick));
    context.stroke();
    context.fillStyle = text;
    context.textAlign = 'right';
    context.fillText(String(tick), left - 6, y(tick) + 4);
  }
  context.fillStyle = text;
  context.textAlign = 'center';
  chart.categories.forEach((label, index) => context.fillText(label, x(index), bottom + 18));
  chart.series.forEach((series, index) => {
    const color = colors[index % colors.length];
    context.fillStyle = color;
    if (chart.kind === 'bar') {
      const bar = Math.min(19, step / (chart.series.length + 2));
      series.values.forEach((value, bucket) => {
        const offset = (index - (chart.series.length - 1) / 2) * (bar + 2);
        context.fillRect(x(bucket) + offset - bar / 2, y(value), bar, bottom - y(value));
      });
      return;
    }
    context.strokeStyle = color;
    context.lineWidth = 2;
    context.beginPath();
    series.values.forEach((value, bucket) => {
      if (bucket === 0) context.moveTo(x(bucket), y(value));
      else context.lineTo(x(bucket), y(value));
    });
    context.stroke();
    series.values.forEach((value, bucket) => {
      context.beginPath();
      context.arc(x(bucket), y(value), 3, 0, Math.PI * 2);
      context.fill();
    });
  });
}

export function WritingChart({ chart }: { chart: Chart }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const { theme } = useTheme();
  const colors = palettes[theme];
  useEffect(() => {
    const node = canvas.current;
    if (!node) return;
    const draw = () => drawChart(node, chart, colors);
    const observer = new ResizeObserver(draw);
    observer.observe(node);
    draw();
    return () => observer.disconnect();
  }, [chart, colors]);
  const table = <table aria-label={chart.title} lang="en">
    <thead><tr><th scope="col">Year</th>{chart.series.map(series => <th key={series.label} scope="col">{series.label}</th>)}</tr></thead>
    <tbody>{chart.categories.map((label, index) => <tr key={label}>
      <th scope="row">{label}</th>{chart.series.map(series => <td key={series.label}>{series.values[index]}</td>)}
    </tr>)}</tbody>
  </table>;
  return <figure className="writing-chart">
    <figcaption><strong lang="en">{chart.title}</strong><span lang="en">{chart.unit}</span></figcaption>
    {chart.kind === 'table' ? table : <>
      <canvas ref={canvas} aria-hidden="true" />
      <ul className="writing-chart-key">{chart.series.map((series, index) => <li key={series.label} lang="en">
        <span aria-hidden="true" style={{ backgroundColor: colors[index % colors.length] }} />{series.label}
      </li>)}</ul>
      <details className="focus-disclosure"><summary>查看数据表</summary>{table}</details>
    </>}
  </figure>;
}

export function ChartFeedback({ check }: { check: ChartCheck }) {
  return <div className="writing-chart-feedback">
    <p><strong>{check.observation}</strong></p>
    {check.quote && <blockquote lang="en">{check.quote}</blockquote>}
    <p>{check.explanation}</p>
  </div>;
}
