from __future__ import annotations
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Any, Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from simulation import (
    Farm,
    ZoneSpec,
    FERTILIZER_PRESETS,
    CROP_PROFILES,
    SOIL_HYDRAULIC_TABLE,
    IRRIGATION_EFFICIENCY,
    get_crop_profile,
    get_soil_props,
    parse_map_csv_text,
    load_map_from_csv,
    generate_custom_grid_map,
)
from sensors import AdaptiveSensorSuite
from storage import FarmManager, DEFAULT_RETENTION_DAYS
from analytics import (
    compute_adaptive_sampling_economics,
)


SCENARIO_CATALOG: Dict[str, Dict[str, Dict[str, str]]] = {
    "normal": {
        "en": {
            "title": "Temperate Highland Baseline",
            "region": "Central Highlands / Da Lat Plateau, Vietnam",
            "climate": "Mild daytime warmth around 22-27°C, cool nights around 16-18°C, moderate 65-75% humidity, and gentle afternoon breeze.",
            "impact": "Ideal baseline for vegetables, strawberries, and Arabica coffee. Evapotranspiration is balanced and crop stress remains low.",
        },
        "vi": {
            "title": "Khí hậu Cao nguyên Ôn hòa",
            "region": "Tây Nguyên / Cao nguyên Đà Lạt, Việt Nam",
            "climate": "Ban ngày ấm dịu 22-27°C, ban đêm mát 16-18°C, độ ẩm trung bình 65-75%, gió nhẹ vào buổi chiều.",
            "impact": "Môi trường chuẩn lý tưởng cho rau ăn lá, dâu tây và cà phê. Tốc độ thoát hơi nước cân bằng, cây sinh trưởng ổn định.",
        },
    },
    "drought": {
        "en": {
            "title": "Prolonged Dry Season",
            "region": "South-Central Coast / Ninh Thuan - Binh Thuan",
            "climate": "Intense sunshine, zero rainfall, low relative humidity around 35-45%, and warm dry winds.",
            "impact": "Soil moisture drops rapidly below the wilting point. Requires drip irrigation, surface mulch, and shade net deployment.",
        },
        "vi": {
            "title": "Mùa Khô Hạn Kéo Dài",
            "region": "Nam Trung Bộ / Ninh Thuận - Bình Thuận",
            "climate": "Nắng gắt kéo dài, hoàn toàn không mưa, độ ẩm không khí thấp 35-45% kèm gió khô nóng.",
            "impact": "Độ ẩm đất tụt nhanh xuống dưới điểm héo. Cần tưới nhỏ giọt định kỳ, phủ rơm giữ ẩm và kéo lưới che nắng.",
        },
    },
    "heavy_rain": {
        "en": {
            "title": "Tropical Monsoon Downpour",
            "region": "Mekong Delta & Central Coastal Plains",
            "climate": "Thick cloud cover, continuous heavy rainfall, near-saturated 88-98% humidity, and slightly acidic rainwater.",
            "impact": "Causes surface runoff from high to low plots, washes away soil nitrogen, and triggers fungal leaf disease. Close rain covers and run fans.",
        },
        "vi": {
            "title": "Mưa Lớn Nhiệt Đới Gió Mùa",
            "region": "Đồng bằng Sông Cửu Long & Duyên hải Miền Trung",
            "climate": "Mây dày đặc, mưa lớn liên tục, độ ẩm bão hòa 88-98% và nước mưa có tính axit nhẹ.",
            "impact": "Gây chảy tràn bề mặt từ vùng cao xuống vùng thấp, rửa trôi phân đạm và bùng phát nấm lá. Cần đóng mái che mưa và bật quạt thông gió.",
        },
    },
    "heat_wave": {
        "en": {
            "title": "Extreme Summer Heatwave",
            "region": "North-Central Foehn Wind Zone / Nghe An - Ha Tinh",
            "climate": "Peak afternoon temperatures reaching 36-40°C, extreme solar radiation, and high atmospheric water demand.",
            "impact": "Plants close stomata to survive, halting growth and burning leaf edges. Activate shade nets, misting, and supplemental irrigation.",
        },
        "vi": {
            "title": "Đợt Nắng Nóng Gió Lào Cực Đoan",
            "region": "Bắc Trung Bộ / Nghệ An - Hà Tĩnh",
            "climate": "Nhiệt độ buổi trưa vọt lên 36-40°C, bức xạ mặt trời gay gắt, không khí hút nước cực mạnh từ tán lá.",
            "impact": "Cây đóng khí khổng tự vệ làm ngừng quang hợp và cháy mép lá. Cần kéo lưới che nắng, bật phun sương hạ nhiệt và tưới bù ẩm.",
        },
    },
    "cold_snap": {
        "en": {
            "title": "Mountain Winter Cold Snap",
            "region": "Northern High Mountains / Sa Pa - Mau Son",
            "climate": "Sharp temperature drop to 6-11°C, overcast sky, low light intensity, and cold night air.",
            "impact": "Slows down plant metabolism and root nutrient uptake. Turn on greenhouse heaters and supplemental grow lights.",
        },
        "vi": {
            "title": "Đợt Rét Đậm Vùng Núi Cao",
            "region": "Vùng núi cao Phía Bắc / Sa Pa - Mẫu Sơn",
            "climate": "Nhiệt độ hạ sâu xuống 6-11°C, trời âm u thiếu nắng, sương lạnh vào ban đêm.",
            "impact": "Làm đình trệ quá trình trao đổi chất và hút dinh dưỡng của rễ. Cần bật máy sưởi ấm và đèn quang hợp nhân tạo.",
        },
    },
    "sensor_fault_storm": {
        "en": {
            "title": "Severe Weather with Sensor Interference",
            "region": "Exposed Highland Valley During Squall Line",
            "climate": "Erratic wind gusts, intermittent rain showers, and electrical interference affecting field sensors.",
            "impact": "Tests how the farm monitoring system handles noisy, stuck, or temporarily disconnected sensors.",
        },
        "vi": {
            "title": "Thời Tiết Bất Thường Gây Nhiễu Cảm Biến",
            "region": "Thung lũng Đồi núi Khi Có Giông Lốc",
            "climate": "Gió giật thất thường, mưa rào ngắt quãng kèm nhiễu điện từ tác động lên thiết bị đo ngoài đồng.",
            "impact": "Dùng để kiểm tra độ ổn định của hệ thống khi cảm biến bị nhiễu tín hiệu, kẹt số đo hoặc mất kết nối tạm thời.",
        },
    },
}


_LIGHT_VARS = """
  color-scheme: light;
  --bg-main: #F4F7F9;
  --bg-sidebar: #FFFFFF;
  --bg-card: #FFFFFF;
  --bg-subtle: #F8FAFC;
  --bg-input: #FFFFFF;
  --bg-btn-sec: #FFFFFF;
  --bg-hover: #F8FAFC;
  --bg-nav-active: #F0FDFA;
  --border-subtle: #E2E8F0;
  --border-strong: #CBD5E1;
  --border-nav-active: #99F6E4;
  --text-primary: #0F172A;
  --text-secondary: #475569;
  --text-muted: #64748B;
  --accent-primary: #0F766E;
  --accent-blue: #0284C7;
  --accent-green: #0F766E;
  --accent-amber: #D97706;
  --accent-rose: #DC2626;
  --delta-pos: #059669;
  --delta-warn: #D97706;
  --delta-crit: #DC2626;
  --header-bg: rgba(244, 247, 249, 0.90);
  --card-shadow: 0 1px 3px rgba(15, 23, 42, 0.05), 0 4px 12px rgba(15, 23, 42, 0.03);
  --feedback-bg: #ECFDF5;
  --feedback-border: #A7F3D0;
  --feedback-text: #065F46;
  --table-head-bg: #F8FAFC;
  --table-row-border: #F1F5F9;
  --table-hover-bg: #F8FAFC;
  --code-bg: #F1F5F9;
  --role-admin-bg: #CCFBF1;
  --role-admin-text: #0F766E;
  --role-admin-border: #99F6E4;
  --role-op-bg: #E0F2FE;
  --role-op-text: #0369A1;
  --role-op-border: #BAE6FD;
  --role-view-bg: #FEF3C7;
  --role-view-text: #B45309;
  --role-view-border: #FDE68A;
  --pill-bg: #F0FDFA;
  --pill-border: #99F6E4;
  --pill-text: #0F766E;
  --alert-info-bg: #EFF6FF;
  --alert-info-text: #1E3A8A;
  --alert-warn-bg: #FFFBEB;
  --alert-warn-text: #92400E;
  --alert-err-bg: #FEF2F2;
  --alert-err-text: #991B1B;
"""

_DARK_VARS = """
  color-scheme: dark;
  --bg-main: #0B1120;
  --bg-sidebar: #0F172A;
  --bg-card: #111C2E;
  --bg-subtle: #162236;
  --bg-input: #0F172A;
  --bg-btn-sec: #1E293B;
  --bg-hover: #334155;
  --bg-nav-active: rgba(20, 184, 166, 0.16);
  --border-subtle: #1E293B;
  --border-strong: #334155;
  --border-nav-active: rgba(45, 212, 191, 0.45);
  --text-primary: #F1F5F9;
  --text-secondary: #94A3B8;
  --text-muted: #94A3B8;
  --accent-primary: #14B8A6;
  --accent-blue: #38BDF8;
  --accent-green: #2DD4BF;
  --accent-amber: #F59E0B;
  --accent-rose: #FB7185;
  --delta-pos: #34D399;
  --delta-warn: #FBBF24;
  --delta-crit: #FB7185;
  --header-bg: rgba(11, 17, 32, 0.88);
  --card-shadow: 0 2px 10px rgba(0, 0, 0, 0.35);
  --feedback-bg: rgba(16, 185, 129, 0.14);
  --feedback-border: rgba(52, 211, 153, 0.38);
  --feedback-text: #A7F3D0;
  --table-head-bg: #162236;
  --table-row-border: #1E293B;
  --table-hover-bg: #1B2840;
  --code-bg: #1E293B;
  --role-admin-bg: rgba(20, 184, 166, 0.18);
  --role-admin-text: #2DD4BF;
  --role-admin-border: rgba(45, 212, 191, 0.40);
  --role-op-bg: rgba(56, 189, 248, 0.18);
  --role-op-text: #38BDF8;
  --role-op-border: rgba(56, 189, 248, 0.40);
  --role-view-bg: rgba(245, 158, 11, 0.18);
  --role-view-text: #FBBF24;
  --role-view-border: rgba(251, 191, 36, 0.38);
  --pill-bg: rgba(20, 184, 166, 0.14);
  --pill-border: rgba(45, 212, 191, 0.35);
  --pill-text: #2DD4BF;
  --alert-info-bg: rgba(56, 189, 248, 0.14);
  --alert-info-text: #BAE6FD;
  --alert-warn-bg: rgba(245, 158, 11, 0.15);
  --alert-warn-text: #FDE68A;
  --alert-err-bg: rgba(244, 63, 94, 0.16);
  --alert-err-text: #FECDD3;
"""


def build_theme_css(theme_mode: str = "system") -> str:
    mode = str(theme_mode or "system").lower().strip()
    dark_canvas_rule = "[data-testid='stDataFrameGlideDataEditor'] canvas { filter: invert(0.92) hue-rotate(180deg); border-radius: 10px; }"
    if mode == "dark":
        override_block = f":root {{{_DARK_VARS}}}\n{dark_canvas_rule}"
    elif mode == "system":
        override_block = f"@media (prefers-color-scheme: dark) {{ :root {{{_DARK_VARS}}}\n{dark_canvas_rule} }}"
    else:
        override_block = ""

    return f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600&display=swap');
:root {{{_LIGHT_VARS}}}
{override_block}
html, body, .stApp, [data-testid='stAppViewContainer'], [data-testid='stMain'] {{
  background-color: var(--bg-main) !important;
  color: var(--text-primary) !important;
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
}}
[data-testid='stHeader'] {{
  background-color: var(--header-bg) !important;
  backdrop-filter: blur(8px) !important;
  border-bottom: 1px solid var(--border-subtle) !important;
}}
[data-testid='stHeader'] button, [data-testid='stExpandSidebarButton'] button, [data-testid='stSidebarCollapseButton'] button {{
  color: var(--text-primary) !important;
}}
[data-testid='stDeployButton'], [data-testid='stAppDeployButton'], .stDeployButton, [data-testid='stStatusWidget'] {{
  display: none !important;
}}
[data-stale='true'], [data-stale='true'] *, .stApp [data-stale='true'], [data-testid='stAppViewBlockContainer'] [data-stale='true'], [data-testid='stVerticalBlock'] [data-stale='true'], [data-testid='stHorizontalBlock'] [data-stale='true'], .element-container, .stPlotlyChart, .stDataFrame, .stMarkdown {{
  opacity: 1 !important;
  filter: none !important;
  transition: none !important;
}}
[data-testid='stSidebar'], [data-testid='stSidebarContent'] {{
  background-color: var(--bg-sidebar) !important;
  border-right: 1px solid var(--border-subtle) !important;
  color: var(--text-primary) !important;
}}
.block-container {{
  padding-top: 4.3rem !important;
  padding-bottom: 3rem !important;
  max-width: 1440px !important;
}}
[data-testid='stVerticalBlockBorderWrapper'] {{
  background-color: var(--bg-card) !important;
  border: 1px solid var(--border-subtle) !important;
  border-radius: 14px !important;
  padding: 18px 20px !important;
  margin-bottom: 14px !important;
  box-shadow: var(--card-shadow) !important;
}}
[data-testid='stWidgetLabel'] p, [data-testid='stWidgetLabel'] label,
[data-testid='stCheckbox'] p, [data-testid='stCheckbox'] label,
[data-testid='stSlider'] [data-testid='stTickBarMin'],
[data-testid='stSlider'] [data-testid='stTickBarMax'],
[data-testid='stSliderThumbValue'] {{
  color: var(--text-secondary) !important;
  font-size: 12.5px !important;
  font-weight: 600 !important;
}}
[data-testid='stCaptionContainer'] p {{
  color: var(--text-muted) !important;
}}
div[data-baseweb='select'] > div,
div[data-baseweb='input'] > div,
div[data-baseweb='base-input'],
[data-testid='stSelectbox'] > div > div,
[data-testid='stSelectbox'] [role='combobox'],
[data-testid='stSelectbox'] [role='button'],
[data-testid='stMultiSelect'] > div > div,
[data-testid='stMultiSelectTagsContainer'],
[data-testid='stTextInputRootElement'],
[data-testid='stNumberInputContainer'] {{
  background-color: var(--bg-input) !important;
  color: var(--text-primary) !important;
  border-color: var(--border-strong) !important;
  border-radius: 9px !important;
}}
div[data-baseweb='select'] span,
div[data-baseweb='select'] input,
div[data-baseweb='select'] svg,
[data-testid='stSelectbox'] div,
[data-testid='stSelectbox'] span,
[data-testid='stSelectbox'] input,
[data-testid='stSelectbox'] svg,
[data-testid='stMultiSelect'] span,
[data-testid='stMultiSelect'] input,
[data-testid='stMultiSelect'] svg,
[data-testid='stTextInputRootElement'] input,
[data-testid='stNumberInputContainer'] input,
input, textarea {{
  color: var(--text-primary) !important;
  -webkit-text-fill-color: var(--text-primary) !important;
}}
[data-testid='stTextInputField'],
[data-testid='stNumberInputField'],
input, textarea {{
  background-color: transparent !important;
}}
input::placeholder, textarea::placeholder {{
  color: var(--text-muted) !important;
  -webkit-text-fill-color: var(--text-muted) !important;
  opacity: 1 !important;
}}
span[data-baseweb='tag'],
span[data-baseweb='tag'] span,
span[data-baseweb='tag'] svg {{
  background-color: var(--pill-bg) !important;
  color: var(--pill-text) !important;
  -webkit-text-fill-color: var(--pill-text) !important;
}}
span[data-baseweb='tag'] {{
  border: 1px solid var(--pill-border) !important;
}}
div[data-baseweb='popover'] > div,
[data-testid='stSelectboxVirtualDropdown'],
[data-testid='stMultiSelectDropdown'],
[data-testid='stPopoverBody'],
[data-testid='stMainMenuPopover'],
[data-testid='stMainMenuList'],
[data-testid='stElementToolbar'],
[data-testid='stDialog'] > div,
ul[role='listbox'] {{
  background-color: var(--bg-card) !important;
  color: var(--text-primary) !important;
  border-color: var(--border-strong) !important;
}}
[data-testid='stSelectboxVirtualDropdown'],
[data-testid='stMultiSelectDropdown'],
[data-testid='stPopoverBody'],
[data-testid='stMainMenuPopover'] {{
  border: 1px solid var(--border-strong) !important;
  border-radius: 10px !important;
  box-shadow: var(--card-shadow) !important;
}}
[data-testid='stSelectboxVirtualDropdown'] ul,
[data-testid='stSelectboxVirtualDropdown'] li,
[data-testid='stMultiSelectDropdown'] ul,
[data-testid='stMultiSelectDropdown'] li,
li[role='option'],
div[role='option'] {{
  background-color: transparent !important;
  color: var(--text-primary) !important;
}}
li[role='option'] *,
div[role='option'] *,
[data-testid='stPopoverBody'] h1,
[data-testid='stPopoverBody'] h2,
[data-testid='stPopoverBody'] h3,
[data-testid='stPopoverBody'] h4,
[data-testid='stPopoverBody'] p,
[data-testid='stPopoverBody'] li,
[data-testid='stPopoverBody'] span,
[data-testid='stPopoverBody'] strong,
[data-testid='stMainMenuItemLabel'],
[data-testid='stMainMenuList'] * {{
  color: var(--text-primary) !important;
}}
li[role='option']:hover,
li[role='option'][data-hovered='true'],
li[role='option'][data-focused='true'],
li[role='option'][aria-selected='true'],
div[role='option']:hover,
div[role='option'][data-hovered='true'],
div[role='option'][data-focused='true'],
div[role='option'][aria-selected='true'] {{
  background-color: var(--bg-nav-active) !important;
  color: var(--accent-primary) !important;
}}
li[role='option']:hover *,
li[role='option'][data-hovered='true'] *,
li[role='option'][aria-selected='true'] *,
div[role='option']:hover *,
div[role='option'][aria-selected='true'] * {{
  color: var(--accent-primary) !important;
}}
[data-testid='stTooltipContent'],
[data-testid='stTooltipErrorContent'],
[data-testid='stDataFrameTooltipContent'] {{
  background-color: var(--bg-subtle) !important;
  color: var(--text-primary) !important;
  border: 1px solid var(--border-strong) !important;
}}
[data-testid='stNumberInput'] button,
[data-testid='stTextInputRootElement'] button,
[data-testid='stFileUploaderDropzone'] {{
  background-color: var(--bg-subtle) !important;
  color: var(--text-primary) !important;
  border-color: var(--border-strong) !important;
}}
[data-testid='stNumberInput'] button svg,
[data-testid='stTextInputRootElement'] button svg,
[data-testid='stFileUploaderDropzone'] small,
[data-testid='stFileUploaderDropzoneInstructions'] * {{
  color: var(--text-secondary) !important;
  fill: currentColor !important;
}}
[data-testid='stFileUploaderDropzone'] button {{
  background-color: var(--bg-card) !important;
  color: var(--text-primary) !important;
  border: 1px solid var(--border-strong) !important;
}}
button[data-baseweb='tab'],
[data-testid='stTab'],
button[role='tab'] {{
  font-weight: 600 !important;
  color: var(--text-secondary) !important;
  background-color: transparent !important;
}}
button[data-baseweb='tab'] p,
[data-testid='stTab'] p,
button[role='tab'] p {{
  color: inherit !important;
}}
button[data-baseweb='tab'][aria-selected='true'],
[data-testid='stTab'][aria-selected='true'],
button[role='tab'][aria-selected='true'] {{
  color: var(--accent-primary) !important;
}}
[data-testid='stAlertContainer'] {{
  border-radius: 10px !important;
}}
[data-testid='stAlertContainer']:has([data-testid='stAlertContentInfo']) {{
  background-color: var(--alert-info-bg) !important;
  color: var(--alert-info-text) !important;
  border: 1px solid var(--border-strong) !important;
}}
[data-testid='stAlertContainer']:has([data-testid='stAlertContentWarning']) {{
  background-color: var(--alert-warn-bg) !important;
  color: var(--alert-warn-text) !important;
  border: 1px solid var(--accent-amber) !important;
}}
[data-testid='stAlertContainer']:has([data-testid='stAlertContentError']) {{
  background-color: var(--alert-err-bg) !important;
  color: var(--alert-err-text) !important;
  border: 1px solid var(--accent-rose) !important;
}}
[data-testid='stAlertContainer']:has([data-testid='stAlertContentSuccess']) {{
  background-color: var(--feedback-bg) !important;
  color: var(--feedback-text) !important;
  border: 1px solid var(--feedback-border) !important;
}}
[data-testid='stAlertContainer'] p,
[data-testid='stAlertContainer'] span,
[data-testid='stAlertContainer'] div,
[data-testid='stAlertContainer'] svg {{
  color: inherit !important;
}}
.stButton button,
.stDownloadButton button,
[data-testid='stBaseButton-secondary'],
[data-testid='stBaseButton-tertiary'],
[data-testid='stPopover'] button,
[data-testid='stPopoverButton'] {{
  background-color: var(--bg-btn-sec) !important;
  color: var(--text-primary) !important;
  -webkit-text-fill-color: var(--text-primary) !important;
  border: 1px solid var(--border-strong) !important;
  border-radius: 9px !important;
  font-size: 12.5px !important;
  font-weight: 600 !important;
  padding: 0.46rem 0.72rem !important;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08) !important;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease !important;
  white-space: nowrap !important;
}}
.stButton button:hover,
.stDownloadButton button:hover,
[data-testid='stBaseButton-secondary']:hover,
[data-testid='stBaseButton-tertiary']:hover,
[data-testid='stPopover'] button:hover,
[data-testid='stPopoverButton']:hover {{
  background-color: var(--bg-hover) !important;
  border-color: var(--accent-primary) !important;
  color: var(--accent-primary) !important;
  -webkit-text-fill-color: var(--accent-primary) !important;
  white-space: normal !important;
  height: auto !important;
  z-index: 20 !important;
}}
.stButton button *,
.stDownloadButton button *,
[data-testid='stBaseButton-secondary'] *,
[data-testid='stBaseButton-tertiary'] *,
[data-testid='stPopoverButton'] * {{
  color: inherit !important;
  -webkit-text-fill-color: inherit !important;
}}
.stButton button[kind='primary'],
[data-testid='stBaseButton-primary'],
.stButton button[kind='primary'] *,
[data-testid='stBaseButton-primary'] * {{
  color: #FFFFFF !important;
  -webkit-text-fill-color: #FFFFFF !important;
}}
.stButton button[kind='primary'],
[data-testid='stBaseButton-primary'] {{
  background: linear-gradient(180deg, #0D9488 0%, #0F766E 100%) !important;
  border-color: #0F766E !important;
  box-shadow: 0 1px 3px rgba(15, 118, 110, 0.28) !important;
  font-weight: 600 !important;
}}
.stButton button[kind='primary']:hover,
[data-testid='stBaseButton-primary']:hover {{
  background: linear-gradient(180deg, #0F766E 0%, #115E59 100%) !important;
  border-color: #115E59 !important;
  color: #FFFFFF !important;
  -webkit-text-fill-color: #FFFFFF !important;
}}
.stButton button:disabled,
.stDownloadButton button:disabled,
[data-testid='stBaseButton-secondary']:disabled,
[data-testid='stBaseButton-primary']:disabled {{
  opacity: 0.48 !important;
  cursor: not-allowed !important;
}}
.ember-feedback {{
  background-color: var(--feedback-bg);
  border: 1px solid var(--feedback-border);
  border-left: 4px solid var(--accent-primary);
  border-radius: 10px;
  padding: 10px 14px;
  font-size: 13px;
  font-weight: 500;
  color: var(--feedback-text);
  margin-bottom: 12px;
}}
.ember-mini-stat {{
  background-color: var(--bg-card);
  border: 1px solid var(--border-subtle);
  border-radius: 12px;
  padding: 11px 13px;
  margin-bottom: 10px;
  box-shadow: var(--card-shadow);
}}
[data-testid='stRadioGroup'],
div[role='radiogroup'] {{
  gap: 4px !important;
}}
[data-testid='stRadioGroup'] label[data-testid='stRadioOption'],
div[role='radiogroup'] label {{
  background-color: transparent !important;
  border: 1px solid transparent !important;
  border-radius: 9px !important;
  padding: 8px 12px !important;
  margin: 0 !important;
  width: 100% !important;
  color: var(--text-primary) !important;
}}
[data-testid='stRadioGroup'] label[data-testid='stRadioOption']:hover,
div[role='radiogroup'] label:hover {{
  background-color: var(--bg-hover) !important;
}}
[data-testid='stRadioOption'][data-selected='true'],
div[role='radiogroup'] label[data-selected='true'],
div[role='radiogroup'] label[data-checked='true'],
div[role='radiogroup'] label:has(input:checked) {{
  background-color: var(--bg-nav-active) !important;
  border-color: var(--border-nav-active) !important;
}}
[data-testid='stRadio'] label p,
[data-testid='stRadio'] [data-testid='stMarkdownContainer'] p,
div[role='radiogroup'] label p,
div[role='radiogroup'] label span {{
  color: var(--text-primary) !important;
  font-size: 13.5px !important;
  font-weight: 500 !important;
}}
[data-testid='stRadio'] [data-testid='stRadioOption'][data-selected='true'] p,
[data-testid='stRadioOption'][data-selected='true'] p,
div[role='radiogroup'] label[data-selected='true'] p,
div[role='radiogroup'] label[data-checked='true'] p,
div[role='radiogroup'] label:has(input:checked) p {{
  color: var(--accent-primary) !important;
  font-weight: 600 !important;
}}
[data-testid='stRadioOption']:not([data-selected='true']) > div > div:first-child {{
  background-color: var(--bg-input) !important;
  border: 1.5px solid var(--border-strong) !important;
}}
.ember-header {{
  background: var(--bg-card);
  border: 1px solid var(--border-subtle);
  border-radius: 14px;
  padding: 18px 22px;
  margin-bottom: 16px;
  box-shadow: var(--card-shadow);
}}
.ember-brand-row {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}}
.ember-brand {{
  display: flex;
  align-items: center;
  gap: 12px;
}}
.ember-brand-title {{
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -0.35px;
  color: var(--text-primary);
  margin: 0;
}}
.ember-status-list {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 6px 22px;
  margin: 0;
  padding: 10px 0 0 18px;
  border-top: 1px solid var(--border-subtle);
  color: var(--text-secondary);
  font-size: 13px;
  line-height: 1.55;
}}
.ember-status-list li {{
  color: var(--text-secondary);
}}
.ember-status-list strong {{
  color: var(--text-primary);
  font-weight: 600;
}}
.ember-card {{
  background: var(--bg-card);
  border: 1px solid var(--border-subtle);
  border-radius: 14px;
  padding: 18px 20px;
  margin-bottom: 14px;
  box-shadow: var(--card-shadow);
}}
.ember-kpi-label {{
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 6px;
}}
.ember-kpi-value {{
  font-size: 28px;
  font-weight: 700;
  letter-spacing: -0.6px;
  color: var(--text-primary);
  font-family: 'Inter', sans-serif;
  line-height: 1.15;
}}
.ember-kpi-delta {{
  font-size: 12.5px;
  margin-top: 8px;
  font-family: 'JetBrains Mono', monospace;
}}
.delta-pos {{ color: var(--delta-pos); font-weight: 600; }}
.delta-warn {{ color: var(--delta-warn); font-weight: 600; }}
.delta-crit {{ color: var(--delta-crit); font-weight: 600; }}
.delta-muted {{ color: var(--text-muted); font-family: 'Inter', sans-serif; }}
.ember-section-title {{
  font-size: 16.5px;
  font-weight: 700;
  color: var(--text-primary);
  margin: 6px 0 12px 0;
  letter-spacing: -0.25px;
}}
.ember-note {{
  background-color: var(--bg-subtle);
  border: 1px solid var(--border-subtle);
  border-left: 3px solid var(--accent-primary);
  border-radius: 10px;
  padding: 10px 14px;
  font-size: 12.8px;
  color: var(--text-secondary);
  line-height: 1.5;
  margin-top: 6px;
  margin-bottom: 14px;
}}
.ember-note strong {{
  color: var(--text-primary);
}}
.ember-scenario-box {{
  background-color: var(--bg-subtle);
  border: 1px solid var(--border-subtle);
  border-left: 3px solid var(--accent-primary);
  border-radius: 10px;
  padding: 11px 13px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-secondary);
  margin-top: 6px;
  margin-bottom: 10px;
}}
.ember-scenario-box div {{
  margin-bottom: 4px;
  color: var(--text-secondary);
}}
.ember-scenario-box strong {{
  color: var(--text-primary);
}}
.ember-scenario-box code,
.ember-table code,
[data-testid='stCode'],
[data-testid='stCode'] > div,
[data-testid='stCode'] pre,
[data-testid='stCode'] code,
[data-testid='stCodeUnhighlighted'],
[data-testid='stCode'] pre span {{
  background: var(--code-bg) !important;
  background-color: var(--code-bg) !important;
  color: var(--text-primary) !important;
  border-radius: 6px;
}}
[data-testid='stCode'] {{
  border: 1px solid var(--border-subtle) !important;
}}
[data-testid='stCode'] button {{
  color: var(--text-secondary) !important;
  background-color: transparent !important;
}}
.ember-scenario-box code, .ember-table code {{
  padding: 1px 6px;
  font-size: 11.5px;
}}
@keyframes runningSweep {{
  0% {{ background-position: 200% center; }}
  100% {{ background-position: -200% center; }}
}}
.running-shimmer {{
  display: inline-block;
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.4px;
  background: linear-gradient(90deg, var(--accent-primary) 0%, #10B981 35%, var(--accent-blue) 55%, var(--accent-primary) 100%);
  background-size: 200% auto;
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  animation: runningSweep 2.0s linear infinite;
}}
.ember-table {{
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  margin-top: 4px;
}}
.ember-table th {{
  text-align: left;
  padding: 10px 12px;
  background-color: var(--table-head-bg);
  color: var(--text-secondary);
  font-weight: 600;
  font-size: 11.8px;
  text-transform: uppercase;
  letter-spacing: 0.3px;
  border-bottom: 1px solid var(--border-subtle);
}}
.ember-table td {{
  padding: 10px 12px;
  border-bottom: 1px solid var(--table-row-border);
  color: var(--text-primary);
}}
.ember-table tr:hover td {{
  background-color: var(--table-hover-bg);
}}
.dot-green {{ display:inline-block; width:8px; height:8px; border-radius:50%; background:#16A34A; margin-right:6px; }}
.dot-amber {{ display:inline-block; width:8px; height:8px; border-radius:50%; background:#D97706; margin-right:6px; }}
.dot-rose {{ display:inline-block; width:8px; height:8px; border-radius:50%; background:#DC2626; margin-right:6px; }}
.role-badge {{ display:inline-block; padding:2px 9px; border-radius:999px; font-size:11px; font-weight:700; letter-spacing:0.4px; text-transform:uppercase; }}
.role-admin {{ background:var(--role-admin-bg); color:var(--role-admin-text); border:1px solid var(--role-admin-border); }}
.role-operator {{ background:var(--role-op-bg); color:var(--role-op-text); border:1px solid var(--role-op-border); }}
.role-viewer {{ background:var(--role-view-bg); color:var(--role-view-text); border:1px solid var(--role-view-border); }}
.farm-id-pill {{ font-family:'JetBrains Mono', monospace; background:var(--pill-bg); border:1px solid var(--pill-border); padding:2px 8px; border-radius:6px; font-size:12px; font-weight:600; color:var(--pill-text); }}
.auth-hero {{
  background: linear-gradient(135deg, #0F766E 0%, #0E7490 55%, #0369A1 100%);
  border-radius: 18px;
  padding: 28px 28px;
  color: #FFFFFF !important;
  box-shadow: 0 12px 30px rgba(15, 118, 110, 0.22);
}}
.auth-hero * {{ color: #FFFFFF !important; }}
.auth-hero-sub {{ color: rgba(255, 255, 255, 0.90) !important; font-size: 14px; line-height: 1.55; margin: 8px 0 18px 0; }}
.auth-feature-item {{
  background: rgba(255, 255, 255, 0.14);
  border: 1px solid rgba(255, 255, 255, 0.24);
  border-radius: 11px;
  padding: 10px 14px;
  margin-bottom: 10px;
  font-size: 13px;
  line-height: 1.45;
}}
[data-testid='stExpander'],
[data-testid='stExpander'] details,
[data-testid='stExpander'] summary,
[data-testid='stExpanderDetails'] {{
  background-color: var(--bg-card) !important;
  border-color: var(--border-subtle) !important;
  color: var(--text-primary) !important;
  border-radius: 10px !important;
}}
[data-testid='stExpander'] summary:hover {{
  background-color: var(--bg-hover) !important;
}}
[data-testid='stExpander'] summary p,
[data-testid='stExpander'] summary span,
[data-testid='stExpanderDetails'] p,
[data-testid='stExpanderDetails'] li,
[data-testid='stExpanderDetails'] div {{
  color: var(--text-primary) !important;
}}
[data-testid='stExpander'] svg {{
  color: var(--text-secondary) !important;
  fill: currentColor !important;
}}
</style>
"""


BRAND_SVG = (
    "<svg width='30' height='30' viewBox='0 0 32 32' fill='none' xmlns='http://www.w3.org/2000/svg'>"
    "<rect width='32' height='32' rx='9' fill='#0F766E'/>"
    "<path d='M10 21.5C10 14.8 15.6 10 22.2 10C22.2 16.7 17.4 22.2 10 21.5Z' fill='#FFFFFF'/>"
    "<path d='M13 19L19.8 12.2' stroke='#0F766E' stroke-width='2' stroke-linecap='round'/>"
    "</svg>"
)


def tr(en_text: str, vi_text: str) -> str:
    return vi_text if st.session_state.get("lang", "en") == "vi" else en_text


def get_client_local_now() -> datetime:
    """Return browser-local naive datetime even when the backend container runs in UTC."""
    try:
        tz_name = getattr(st.context, "timezone", None)
        if tz_name:
            return datetime.now(ZoneInfo(str(tz_name))).replace(tzinfo=None)
    except Exception:
        pass
    try:
        tz_offset = getattr(st.context, "timezone_offset", None)
        if isinstance(tz_offset, (int, float)):
            return datetime.now(timezone(timedelta(minutes=-int(tz_offset)))).replace(tzinfo=None)
    except Exception:
        pass
    env_tz = os.getenv("VFL_TIMEZONE", "").strip()
    if env_tz:
        try:
            return datetime.now(ZoneInfo(env_tz)).replace(tzinfo=None)
        except Exception:
            pass
    return datetime.now()


def is_effective_dark() -> bool:
    mode = st.session_state.get("theme_mode", "system")
    if mode == "dark":
        return True
    if mode == "light":
        return False
    theme_ctx = getattr(st.context, "theme", None)
    t_type = theme_ctx.get("type") if isinstance(theme_ctx, dict) else getattr(theme_ctx, "type", None)
    return t_type == "dark"


def get_plotly_theme() -> Dict[str, Any]:
    if is_effective_dark():
        return {
            "paper_bg": "rgba(0,0,0,0)",
            "plot_bg": "#111C2E",
            "font_color": "#F1F5F9",
            "axis_color": "#94A3B8",
            "grid_color": "#1E293B",
            "heatmap_text": "#F8FAFC",
            "pos_scale": [[0.0, "#1E3A5F"], [0.45, "#0F766E"], [1.0, "#10B981"]],
            "warn_scale": [[0.0, "#1E3A5F"], [0.5, "#B45309"], [1.0, "#BE123C"]],
            "moisture_line": "#38BDF8",
            "moisture_fill": "rgba(56, 189, 248, 0.14)",
            "temp_line": "#FB7185",
            "soil_temp_line": "#FBBF24",
            "n_line": "#2DD4BF",
            "k_line": "#A78BFA",
            "p_line": "#34D399",
            "health_line": "#34D399",
            "disease_line": "#FB7185",
            "bar_day": "#14B8A6",
            "bar_eve": "#F59E0B",
            "bar_night": "#38BDF8",
        }
    return {
        "paper_bg": "rgba(0,0,0,0)",
        "plot_bg": "#FFFFFF",
        "font_color": "#0F172A",
        "axis_color": "#475569",
        "grid_color": "#E2E8F0",
        "heatmap_text": "#0F172A",
        "pos_scale": [[0.0, "#E0F2FE"], [0.45, "#99F6E4"], [1.0, "#6EE7B7"]],
        "warn_scale": [[0.0, "#DBEAFE"], [0.5, "#FDE68A"], [1.0, "#FCA5A5"]],
        "moisture_line": "#0284C7",
        "moisture_fill": "rgba(2, 132, 199, 0.10)",
        "temp_line": "#E11D48",
        "soil_temp_line": "#D97706",
        "n_line": "#0F766E",
        "k_line": "#7C3AED",
        "p_line": "#16A34A",
        "health_line": "#16A34A",
        "disease_line": "#E11D48",
        "bar_day": "#0F766E",
        "bar_eve": "#D97706",
        "bar_night": "#0284C7",
    }


def render_theme_selector(key_suffix: str) -> None:
    opts = ["system", "light", "dark"]
    labels = {
        "system": tr("Theme: System", "Giao diện: Hệ thống"),
        "light": tr("Theme: Light", "Giao diện: Sáng"),
        "dark": tr("Theme: Dark", "Giao diện: Tối"),
    }
    cur = st.session_state.get("theme_mode", "system")
    if cur not in opts:
        cur = "system"
        st.session_state.theme_mode = cur
    chosen = st.selectbox(
        tr("Appearance", "Chế độ hiển thị"),
        options=opts,
        index=opts.index(cur),
        format_func=lambda k: labels[k],
        key=f"w_theme_mode_{key_suffix}",
        label_visibility="collapsed",
    )
    if chosen != cur:
        st.session_state.theme_mode = chosen
        _rerun_app()


def get_data_dir() -> Path:
    env_dir = os.getenv("VFL_DATA_DIR", "").strip()
    return Path(env_dir) if env_dir else (ROOT_DIR / "data")


@st.cache_resource
def get_farm_manager(data_dir_str: str, enable_mqtt: bool = True) -> FarmManager:
    return FarmManager(data_dir=Path(data_dir_str), enable_mqtt=enable_mqtt)


def get_active_manager() -> FarmManager:
    enable_mqtt = os.getenv("VFL_ENABLE_MQTT", "1").strip() != "0"
    return get_farm_manager(str(get_data_dir()), enable_mqtt=enable_mqtt)


def _rerun_app() -> None:
    st.rerun(scope="app")


def init_session_state() -> None:
    if "lang" not in st.session_state:
        st.session_state.lang = "en"
    if "theme_mode" not in st.session_state:
        st.session_state.theme_mode = "system"
    if "auto_run" not in st.session_state:
        st.session_state.auto_run = False
    if "last_action_feedback" not in st.session_state:
        st.session_state.last_action_feedback = ""
    if "ctrl_needs_resync" not in st.session_state:
        st.session_state.ctrl_needs_resync = True
    if "sensor_log" not in st.session_state:
        st.session_state.sensor_log = []


def _clear_farm_session() -> None:
    for key in (
        "active_farm_id",
        "active_farm_name",
        "active_farm_perm",
        "visible_zones",
        "farm",
        "loaded_farm_version",
        "loaded_farm_meta",
        "history",
        "recent_commands",
        "recent_faas_events",
        "sensor_suite",
        "sensor_log",
        "ctrl_ui",
        "ctrl_synced_zone",
        "w_ctrl_target_zone",
        "w_charts_scope",
    ):
        st.session_state.pop(key, None)
    st.session_state.auto_run = False


def _logout() -> None:
    st.session_state.pop("auth_user", None)
    st.session_state.pop("lobby_notice", None)
    st.session_state.last_action_feedback = ""
    _clear_farm_session()


def _load_active_farm_into_session(
    manager: FarmManager, user_id: int, farm_id: str
) -> None:
    ctx = manager.open_farm_by_id(
        user_id=user_id, farm_id=farm_id, client_now=get_client_local_now()
    )
    old_zones = (
        list(st.session_state.farm.zones.keys())
        if "farm" in st.session_state and st.session_state.farm is not None
        else []
    )
    new_zones = list(ctx["farm"].zones.keys())
    st.session_state.active_farm_id = ctx["farm_id"]
    st.session_state.active_farm_name = ctx["farm_name"]
    st.session_state.active_farm_perm = ctx["permission"]
    st.session_state.visible_zones = ctx["visible_zones"]
    st.session_state.farm = ctx["farm"]
    st.session_state.loaded_farm_version = ctx["version"]
    st.session_state.loaded_farm_meta = ctx["meta"]
    st.session_state.history = ctx["history"]
    st.session_state.recent_commands = ctx["recent_commands"]
    st.session_state.recent_faas_events = ctx["recent_faas_events"]
    st.session_state.ctrl_needs_resync = True
    if "sensor_suite" not in st.session_state or old_zones != new_zones:
        st.session_state.sensor_suite = AdaptiveSensorSuite(new_zones, seed=ctx["farm"].seed)


def _apply_mutation_result(manager: FarmManager, user_id: int, farm_id: str) -> None:
    _load_active_farm_into_session(manager, user_id, farm_id)


def _visible_aggregates(farm: Farm, visible_zones: List[str], is_admin: bool) -> dict:
    agg = farm.aggregate_metrics()
    if is_admin or not visible_zones:
        return agg
    z_list = [farm.zones[z] for z in visible_zones if z in farm.zones]
    if not z_list:
        return agg
    n = len(z_list)
    scoped = dict(agg)
    scoped["air_temp_c"] = round(sum(z.local_air_temp_c for z in z_list) / n, 2)
    scoped["humidity_pct"] = round(sum(z.local_humidity_pct for z in z_list) / n, 2)
    scoped["vpd_kpa"] = round(sum(z.local_vpd_kpa for z in z_list) / n, 2)
    scoped["avg_soil_moisture_pct"] = round(sum(z.soil.moisture_pct for z in z_list) / n, 2)
    scoped["avg_soil_temp_c"] = round(sum(z.soil.soil_temp_c for z in z_list) / n, 2)
    scoped["avg_nitrogen_mg_kg"] = round(sum(z.nutrient.nitrogen_mg_kg for z in z_list) / n, 2)
    scoped["avg_phosphorus_mg_kg"] = round(sum(z.nutrient.phosphorus_mg_kg for z in z_list) / n, 2)
    scoped["avg_potassium_mg_kg"] = round(sum(z.nutrient.potassium_mg_kg for z in z_list) / n, 2)
    scoped["avg_soil_ph"] = round(sum(z.nutrient.ph for z in z_list) / n, 2)
    scoped["avg_soil_ec_ds_m"] = round(sum(z.nutrient.ec_ds_m for z in z_list) / n, 2)
    scoped["avg_crop_health_pct"] = round(sum(z.crop.health_score_pct for z in z_list) / n, 2)
    scoped["avg_disease_risk_pct"] = round(sum(z.crop.disease_risk_pct for z in z_list) / n, 2)
    return scoped


def DARK_COLORSCALES():
    return DARK_MAP_POS_SCALE, DARK_MAP_WARN_SCALE


DARK_MAP_POS_SCALE = [
    [0.0, "#E0F2FE"],
    [0.45, "#99F6E4"],
    [1.0, "#6EE7B7"],
]

DARK_MAP_WARN_SCALE = [
    [0.0, "#DBEAFE"],
    [0.5, "#FDE68A"],
    [1.0, "#FCA5A5"],
]


def sync_controls_ui_from_farm(target_zone: str, visible_zones: List[str], force: bool = False) -> tuple[dict, bool]:
    farm: Farm = st.session_state.farm
    fallback_zone = visible_zones[0] if visible_zones else next(iter(farm.zones.keys()))
    if target_zone != "ALL" and target_zone not in farm.zones:
        target_zone = fallback_zone
    ref_zone = farm.zones[fallback_zone] if target_zone == "ALL" else farm.zones[target_zone]
    did_resync = False
    if "ctrl_ui" not in st.session_state:
        st.session_state.ctrl_ui = {
            "target_zone": target_zone,
            "irrig_liters": 450,
            "irrig_method": "drip",
            "fert_preset": "npk_balanced",
            "shade": int(ref_zone.actuators.shade_pct),
            "rain": int(ref_zone.actuators.rain_cover_pct),
            "fan": int(ref_zone.actuators.ventilation_fan_pct),
            "light": int(ref_zone.actuators.grow_light_umol),
            "mulch": bool(ref_zone.actuators.mulch_active),
            "mist": bool(ref_zone.actuators.misting_Active),
            "auto": bool(ref_zone.actuators.auto_control_enabled),
            "wind": bool(ref_zone.actuators.windbreak_active),
            "heat": bool(ref_zone.actuators.heater_active),
            "co2": bool(ref_zone.actuators.co2_enrichment_active),
        }
        st.session_state.ctrl_synced_zone = target_zone
        st.session_state.ctrl_needs_resync = False
        did_resync = True
    elif force or st.session_state.get("ctrl_needs_resync", False) or st.session_state.get("ctrl_synced_zone") != target_zone:
        ui = st.session_state.ctrl_ui
        ui["target_zone"] = target_zone
        ui["shade"] = int(ref_zone.actuators.shade_pct)
        ui["rain"] = int(ref_zone.actuators.rain_cover_pct)
        ui["fan"] = int(ref_zone.actuators.ventilation_fan_pct)
        ui["light"] = int(ref_zone.actuators.grow_light_umol)
        ui["mulch"] = bool(ref_zone.actuators.mulch_active)
        ui["mist"] = bool(ref_zone.actuators.misting_Active)
        ui["auto"] = bool(ref_zone.actuators.auto_control_enabled)
        ui["wind"] = bool(ref_zone.actuators.windbreak_active)
        ui["heat"] = bool(ref_zone.actuators.heater_active)
        ui["co2"] = bool(ref_zone.actuators.co2_enrichment_active)
        st.session_state.ctrl_synced_zone = target_zone
        st.session_state.ctrl_needs_resync = False
        did_resync = True
    return st.session_state.ctrl_ui, did_resync


def compute_delta_str(
    key: str,
    unit: str = "",
    decimals: int = 1,
    hist: Optional[List[dict]] = None,
) -> tuple[str, str]:
    series = hist if hist is not None else st.session_state.get("history", [])
    if len(series) < 2:
        return f"0.0{unit}", "delta-muted"
    curr = float(series[-1].get(key, 0.0))
    if "sim_minute" in series[-1] and series[-1].get("sim_minute") is not None:
        target_min = int(series[-1]["sim_minute"]) - 60
        prev_idx = 0
        for i in range(len(series) - 2, -1, -1):
            if int(series[i].get("sim_minute", 0)) <= target_min:
                prev_idx = i
                break
    else:
        prev_idx = max(0, len(series) - 7)
    prev = float(series[prev_idx].get(key, curr))
    diff = curr - prev
    arrow = "↑" if diff >= 0 else "↓"
    sign = "+" if diff >= 0 else ""
    cls = "delta-pos" if abs(diff) < 5.0 else "delta-warn"
    return f"{sign}{diff:.{decimals}f}{unit} {arrow}", cls


def render_kpi_card(
    label: str,
    value_str: str,
    delta_str: str,
    delta_cls: str,
    compare_text: str,
    accent_color: str = "#0F766E",
) -> str:
    return (
        f"<div class='ember-card' style='border-top: 3px solid {accent_color};'>"
        f"<div class='ember-kpi-label'>{label}</div>"
        f"<div class='ember-kpi-value'>{value_str}</div>"
        f"<div class='ember-kpi-delta'><span class='{delta_cls}'>{delta_str}</span> "
        f"<span class='delta-muted'>{compare_text}</span></div>"
        f"</div>"
    )


def build_user_friendly_recommendations(
    zones_flat: List[dict],
    agg: dict,
    include_farm_wide: bool = True,
) -> List[Dict[str, str]]:
    recs: List[Dict[str, str]] = []
    if include_farm_wide and agg.get("reservoir_liters", 50000.0) < 8000.0:
        recs.append({
            "severity": "CRITICAL",
            "zone_id": tr("Water Tank", "Bể chứa"),
            "target_zone": "ALL",
            "action_type": "fix_low_reservoir",
            "action_key": "fix_low_reservoir",
            "title": tr("Low Water Tank Reserve", "Mực nước bể chứa thấp"),
            "detail": tr("Main irrigation reservoir is running low.", "Lượng nước dự trữ trong bể chính đang xuống thấp."),
            "recommendation": tr("Refill the water tank by +40,000 L immediately.", "Bơm bổ sung ngay +40,000 Lít nước vào bể chứa."),
        })

    for z in zones_flat:
        zid = z["zone_id"]
        prof = get_crop_profile(z["crop_type"])
        m = z["soil_moisture_pct"]
        temp = z["local_air_temp_c"]
        ph = z["soil_ph"]
        dis = z["disease_risk_pct"]
        nit = z["nitrogen_mg_kg"]

        s_fc = SOIL_HYDRAULIC_TABLE.get(str(z.get("soil_type", "loam")).lower(), SOIL_HYDRAULIC_TABLE["loam"]).field_capacity_pct
        dry_thresh = min(s_fc - 2.0, max(18.0, prof.optimal_moisture_min_pct - 4.0))
        wet_thresh = prof.optimal_moisture_max_pct + 6.0
        heat_thresh = max(32.5, prof.optimal_temp_max_c + 3.0)
        cold_thresh = min(13.0, prof.optimal_temp_min_c - 3.0)

        if m < dry_thresh:
            recs.append({
                "severity": "CRITICAL",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_dry_soil",
                "title": f"{tr('Dry Soil', 'Đất khô hạn')} — {m:.1f}%",
                "detail": tr("Root zone moisture has dropped below the safe crop threshold.", "Độ ẩm vùng rễ đã tụt xuống dưới ngưỡng an toàn của cây."),
                "recommendation": tr("Apply scaled Drip Irrigation and enable Surface Mulch.", "Tưới nhỏ giọt theo diện tích và bật phủ rơm giữ ẩm."),
            })
        elif m > wet_thresh:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_excess_water",
                "title": f"{tr('Excess Soil Water', 'Đất thừa ẩm')} — {m:.1f}%",
                "detail": tr("Soil is overly saturated and roots may lack oxygen.", "Đất đang quá ướt, rễ cây có nguy cơ thiếu oxy."),
                "recommendation": tr("Close Rain Roof 100%, boost fans, and drain excess water.", "Đóng mái che mưa 100%, bật quạt và thoát nước dư thừa."),
            })

        if temp > heat_thresh:
            recs.append({
                "severity": "CRITICAL",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_heat_stress",
                "title": f"{tr('High Heat Stress', 'Căng thẳng nhiệt độ cao')} — {temp:.1f}°C",
                "detail": tr("High air temperature is causing rapid leaf water loss.", "Nhiệt độ không khí cao làm lá cây mất nước rất nhanh."),
                "recommendation": tr("Deploy Shade Net to 75%, turn on Cooling Mist and 85% Fans.", "Kéo lưới che nắng 75%, bật phun sương và quạt 85%."),
            })
        elif temp < cold_thresh:
            recs.append({
                "severity": "CRITICAL",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_cold_stress",
                "title": f"{tr('Low Temperature Cold Stress', 'Căng thẳng rét đậm')} — {temp:.1f}°C",
                "detail": tr("Low air temperature slows root uptake and crop metabolism.", "Nhiệt độ quá thấp làm chậm trao đổi chất và hút dinh dưỡng."),
                "recommendation": tr("Enable Frost Heater +8°C and close Rain Roof 80%.", "Bật máy sưởi chống rét +8°C và đóng mái che 80%."),
            })

        if nit < 85.0:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_low_nitrogen",
                "title": f"{tr('Low Soil Nitrogen', 'Thiếu hụt Đạm trong đất')} — {nit:.0f} mg/kg",
                "detail": tr("Nitrogen has been depleted by crop uptake or rain leaching.", "Lượng đạm đã giảm do cây hút hoặc bị nước mưa rửa trôi."),
                "recommendation": tr("Apply Balanced 20-20-20 Fertilizer immediately.", "Bón bổ sung ngay phân cân bằng NPK 20-20-20."),
            })

        if ph < 5.5:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_low_ph",
                "title": f"{tr('Acidic Soil pH', 'Đất bị chua · pH thấp')} — pH {ph:.2f}",
                "detail": tr("Acidic soil locks out nutrients outside pH 6.0-6.8.", "Đất chua làm rễ cây khó hấp thụ phân bón ngoài pH 6.0-6.8."),
                "recommendation": tr("Add Agricultural Lime · 3.0 kg per 100m² to raise pH.", "Bón Vôi nông nghiệp · 3.0 kg trên 100m² để nâng độ pH."),
            })
        elif ph > 7.3:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_high_ph",
                "title": f"{tr('Alkaline Soil pH', 'Đất bị kiềm · pH cao')} — pH {ph:.2f}",
                "detail": tr("Alkaline soil reduces micronutrient availability.", "Đất kiềm làm giảm khả năng hấp thụ vi lượng của rễ."),
                "recommendation": tr("Add Elemental Sulfur · 2.5 kg per 100m² to lower pH.", "Bón Lưu huỳnh · 2.5 kg trên 100m² để hạ độ pH về ngưỡng tối ưu."),
            })

        if dis > 35.0:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_fungal_risk",
                "title": f"{tr('Leaf Fungal Risk', 'Nguy cơ nấm hại lá')} — {dis:.0f}%",
                "detail": tr("High humidity and wet leaves favor fungal spores.", "Độ ẩm cao và lá ướt kéo dài tạo điều kiện cho nấm phát triển."),
                "recommendation": tr("Spray Bio-Fungicide and set Ventilation Fans to 80%.", "Phun chế phẩm trừ nấm sinh học và bật quạt thông gió 80%."),
            })

    if not recs:
        recs.append({
            "severity": "OK",
            "zone_id": tr("Visible Plots", "Phân khu được cấp"),
            "target_zone": "NONE",
            "action_type": "none",
            "title": tr("All Permitted Plots Operating in Optimal Range", "Các phân khu được phép đang ở trạng thái tối ưu"),
            "detail": tr("Soil moisture, temperature, pH, and plant health are balanced.", "Độ ẩm đất, nhiệt độ, pH và sức khỏe cây trồng đều nằm trong ngưỡng lý tưởng."),
            "recommendation": tr("Continue current schedule and monitor trend charts.", "Duy trì lịch chăm sóc hiện tại và theo dõi biểu đồ xu hướng."),
        })
    sev_order = {"CRITICAL": 0, "WARNING": 1, "OK": 2}
    recs.sort(key=lambda r: sev_order.get(r["severity"], 9))
    return recs


def render_auth_screen(manager: FarmManager) -> None:
    lang = st.session_state.get("lang", "en")
    top_l, top_theme, top_r = st.columns([4.2, 1.4, 1.3])
    with top_l:
        st.markdown(
            f"<div style='display:flex; align-items:center; gap:12px; padding:4px 0 12px 0;'>"
            f"{BRAND_SVG}"
            f"<div><div style='font-size:20px; font-weight:800; color:var(--text-primary); letter-spacing:-0.4px;'>Virtual Farm Lab</div>"
            f"<div style='font-size:12.5px; color:var(--text-muted);'>{tr('Cloud Agronomic Digital Twin & Multi-Tenant SaaS', 'Nền tảng Nông trại Số Đa người dùng trên Đám mây')}</div></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
    with top_theme:
        render_theme_selector("auth")
    with top_r:
        lang_label = "Tiếng Việt" if lang == "en" else "English"
        if st.button(f"{tr('Language', 'Ngôn ngữ')}: {lang_label}", key="btn_auth_lang", type="primary", width="stretch"):
            st.session_state.lang = "vi" if lang == "en" else "en"
            _rerun_app()

    col_hero, col_form = st.columns([1.15, 1.0], gap="large")
    with col_hero:
        st.markdown(
            f"<div class='auth-hero'>"
            f"<div style='font-size:11.5px; font-weight:700; letter-spacing:0.8px; text-transform:uppercase; opacity:0.85;'>"
            f"{tr('Smart Agriculture Platform', 'Hệ thống Nông nghiệp Thông minh')}</div>"
            f"<h2 style='font-size:26px; font-weight:800; margin:6px 0 8px 0; line-height:1.2;'>"
            f"{tr('Monitor & Control Every Plot in Real Time', 'Giám sát & Điều khiển Từng Phân khu Theo Thời gian thực')}</h2>"
            f"<div class='auth-hero-sub'>"
            f"{tr('Built with isolated SQLite farm databases, strict zone-level RBAC permissions, automatic 2-second multi-user synchronization, and 30-day rolling log cleanup.', 'Kiến trúc tách riêng CSDL SQLite cho từng nông trại, phân quyền chặt chẽ đến từng phân khu, đồng bộ đa người dùng tự động mỗi 2 giây và dọn log quá 30 ngày.')}"
            f"</div>"
            f"<div class='auth-feature-item'><strong>1. {tr('Single System Admin Ownership', 'Phân cấp 1 Admin Hệ thống duy nhất')}</strong><br>"
            f"{tr('Only the System Admin creates farms and delegates operator/viewer permissions.', 'Chỉ tài khoản Admin hệ thống mới được tạo nông trại và phân quyền cho thành viên.')}</div>"
            f"<div class='auth-feature-item'><strong>2. {tr('Per-Farm Isolated SQLite DB', 'CSDL SQLite Độc lập Từng Nông trại')}</strong><br>"
            f"{tr('Each Farm ID runs its own WAL-mode database with automated 30-day log pruning.', 'Mỗi Farm ID dùng một tệp .db riêng biệt, tự động xóa dữ liệu cũ quá 30 ngày.')}</div>"
            f"<div class='auth-feature-item' style='margin-bottom:0;'><strong>3. {tr('Real-Time Multi-User Sync', 'Đồng bộ Đa người dùng 2 Giây')}</strong><br>"
            f"{tr('Changes in irrigation, climate, or alerts sync immediately across all connected browsers.', 'Thao tác tưới tiêu hoặc điều chỉnh khí hậu đồng bộ tức thì giữa mọi người dùng.')}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )

    with col_form:
        tab_login, tab_reg = st.tabs([tr("Sign In", "Đăng nhập"), tr("Create Account", "Đăng ký tài khoản")])
        with tab_login:
            with st.container(border=True):
                st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Welcome back', 'Đăng nhập tài khoản')}</div>", unsafe_allow_html=True)
                login_user = st.text_input(tr("Username", "Tên đăng nhập"), key="auth_login_user")
                login_pw = st.text_input(tr("Password", "Mật khẩu"), type="password", key="auth_login_pw")
                if st.button(tr("Sign In", "Đăng nhập"), key="btn_login_submit", type="primary", width="stretch"):
                    acc = manager.authenticate_user(login_user, login_pw)
                    if acc is None:
                        st.error(tr("Invalid username or password.", "Sai tên đăng nhập hoặc mật khẩu."))
                    else:
                        st.session_state.auth_user = acc
                        _rerun_app()
        with tab_reg:
            with st.container(border=True):
                has_admin = manager.has_any_user()
                if not has_admin:
                    st.info(
                        tr(
                            "First account created on this server becomes the sole System Admin (can create and manage farms).",
                            "Tài khoản đầu tiên đăng ký trên máy chủ sẽ trở thành Admin duy nhất của hệ thống (được quyền tạo & quản lý nông trại).",
                        )
                    )
                else:
                    st.info(
                        tr(
                            "System Admin is already set up. New registrations create Member accounts (join farms using a Farm ID granted by the Admin).",
                            "Hệ thống đã có Admin. Tài khoản đăng ký mới sẽ là tài khoản Thành viên (vào nông trại bằng Farm ID do Admin cấp).",
                        )
                    )
                reg_user = st.text_input(
                    tr("Choose Username (3-32 chars)", "Tên đăng nhập (3-32 ký tự)"),
                    key="auth_reg_user",
                )
                reg_pw = st.text_input(
                    tr("Password (min 4 chars)", "Mật khẩu (tối thiểu 4 ký tự)"),
                    type="password",
                    key="auth_reg_pw",
                )
                reg_pw2 = st.text_input(
                    tr("Confirm Password", "Nhập lại mật khẩu"),
                    type="password",
                    key="auth_reg_pw2",
                )
                if st.button(tr("Register & Sign In", "Đăng ký & Đăng nhập"), key="btn_reg_submit", type="primary", width="stretch"):
                    if reg_pw != reg_pw2:
                        st.error(tr("Passwords do not match.", "Mật khẩu xác nhận không khớp."))
                    else:
                        try:
                            acc = manager.register_user(reg_user, reg_pw)
                            st.session_state.auth_user = acc
                            _rerun_app()
                        except ValueError as exc:
                            st.error(str(exc))


def render_farm_lobby(manager: FarmManager) -> None:
    user = st.session_state.auth_user
    fresh_user = manager.get_user_by_id(user["id"])
    if fresh_user is not None:
        st.session_state.auth_user = fresh_user
        user = fresh_user
    is_sys_admin = bool(user.get("is_system_admin", False))
    lang = st.session_state.get("lang", "en")

    role_badge_html = (
        f"<span class='role-badge role-admin'>ADMIN · @{user['username']}</span>"
        if is_sys_admin
        else f"<span class='role-badge role-operator'>MEMBER · @{user['username']}</span>"
    )
    subtitle_txt = (
        tr(
            "Enter a Farm ID granted to you by its Admin, or create your own farm as System Admin.",
            "Nhập Mã Nông trại (Farm ID) hoặc khởi tạo nông trại mới với quyền Admin hệ thống.",
        )
        if is_sys_admin
        else tr(
            "Enter a Farm ID granted to you by the Admin, or open an authorized farm below.",
            "Nhập Mã Nông trại (Farm ID) đã được Admin cấp quyền, hoặc mở nông trại được cấp bên dưới.",
        )
    )

    c1, c_theme, c2, c3 = st.columns([3.6, 1.35, 1.3, 1.15])
    with c1:
        st.markdown(
            f"<div class='ember-header'>"
            f"<div class='ember-brand-row'>"
            f"<div class='ember-brand'>{BRAND_SVG}<h1 class='ember-brand-title'>Virtual Farm Lab — {tr('Farm Portal', 'Cổng Nông trại')}</h1></div>"
            f"{role_badge_html}"
            f"</div>"
            f"<div style='color:var(--text-secondary); font-size:13px;'>"
            f"{subtitle_txt}"
            f"</div></div>",
            unsafe_allow_html=True,
        )
    with c_theme:
        render_theme_selector("lobby")
    with c2:
        lang_label = "Tiếng Việt" if lang == "en" else "English"
        if st.button(f"{tr('Language', 'Ngôn ngữ')}: {lang_label}", key="btn_lobby_lang", type="primary", width="stretch"):
            st.session_state.lang = "vi" if lang == "en" else "en"
            _rerun_app()
    with c3:
        if st.button(tr("Sign Out", "Đăng xuất"), key="btn_lobby_logout", width="stretch"):
            _logout()
            _rerun_app()

    notice = st.session_state.pop("lobby_notice", "")
    if notice:
        st.warning(notice)
    fb = st.session_state.get("last_action_feedback", "")
    if fb:
        st.markdown(f"<div class='ember-feedback'>{fb}</div>", unsafe_allow_html=True)

    def _render_join_farm_card() -> None:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('1. Enter Farm by Unique Farm ID', '1. Vào Nông trại bằng Farm ID')}</div>", unsafe_allow_html=True)
            join_id = st.text_input(
                tr("Farm ID (e.g. VFL-XXXXXX)", "Mã Nông trại (VD: VFL-XXXXXX)"),
                key="lobby_join_farm_id",
            )
            st.markdown(
                f"<div style='font-size:12px; color:var(--text-muted); margin-bottom:10px;'>"
                f"{tr('Note: Your username must first be granted access and specific zones by that farm Admin.', 'Lưu ý: Admin của nông trại đó phải cấp quyền tài khoản và phân khu cho bạn trước thì mới vào được.')}</div>",
                unsafe_allow_html=True,
            )
            if st.button(tr("Open Farm by ID", "Mở Nông trại theo ID"), key="btn_open_farm_by_id", type="primary", width="stretch"):
                try:
                    _load_active_farm_into_session(manager, user["id"], join_id)
                    st.session_state.last_action_feedback = ""
                    _rerun_app()
                except (ValueError, LookupError, PermissionError) as exc:
                    st.error(str(exc))

    if is_sys_admin:
        col_left, col_right = st.columns(2)
        with col_left:
            _render_join_farm_card()
        with col_right:
            with st.container(border=True):
                st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('2. Create New Farm (System Admin)', '2. Tạo Nông trại mới (Admin hệ thống)')}</div>", unsafe_allow_html=True)
                new_name = st.text_input(
                    tr("Farm Name", "Tên nông trại"),
                    value=f"{user['username']}'s Farm",
                    key="lobby_create_farm_name",
                )
                scen_keys = list(SCENARIO_CATALOG.keys())
                init_scen = st.selectbox(
                    tr("Starting Climate Scenario", "Kịch bản thời tiết khởi đầu"),
                    options=scen_keys,
                    format_func=lambda k: SCENARIO_CATALOG[k][lang]["title"],
                    key="lobby_create_scen",
                )
                if st.button(tr("Create Farm & Launch Workspace", "Khởi tạo Nông trại & Vào làm việc"), key="btn_create_farm", type="primary", width="stretch"):
                    try:
                        res = manager.create_farm_for_user(
                            user_id=user["id"],
                            name=new_name,
                            scenario_id=init_scen,
                            start_time=get_client_local_now(),
                        )
                        _load_active_farm_into_session(manager, user["id"], res["farm_id"])
                        st.session_state.last_action_feedback = tr(
                            f"Created farm '{res['name']}' (ID: {res['farm_id']}). Each farm uses its own SQLite DB with 30-day log retention.",
                            f"Đã tạo nông trại '{res['name']}' (ID: {res['farm_id']}). Nông trại có CSDL SQLite riêng & tự động dọn log quá 30 ngày.",
                        )
                        _rerun_app()
                    except (ValueError, PermissionError) as exc:
                        st.error(str(exc))
    else:
        _render_join_farm_card()

    st.markdown(f"<div class='ember-section-title'>{tr('Your Authorized Farms', 'Danh sách Nông trại Bạn có quyền truy cập')}</div>", unsafe_allow_html=True)
    my_farms = manager.list_user_farms(user["id"])
    if not my_farms:
        empty_msg = (
            tr("No farms yet. Create a new farm on the right or enter an existing Farm ID.", "Chưa có nông trại nào. Hãy tạo nông trại mới ở mục 2 bên phải.")
            if is_sys_admin
            else tr(
                "No farms assigned yet. Ask the System Admin to grant your username access to a Farm ID, then enter it above.",
                "Bạn chưa được cấp quyền vào nông trại nào. Hãy gửi username cho Admin để được cấp quyền phân khu, sau đó nhập Farm ID ở trên.",
            )
        )
        st.markdown(
            f"<div class='ember-note'>{empty_msg}</div>",
            unsafe_allow_html=True,
        )
    else:
        border_accent_map = {"admin": "var(--accent-green)", "operator": "var(--accent-blue)", "viewer": "var(--accent-amber)"}
        for idx, fm in enumerate(my_farms):
            role = fm["role"]
            badge_cls = f"role-{role}"
            accent = border_accent_map.get(role, "var(--accent-green)")
            zones_txt = tr("All Zones (Full Control)", "Toàn bộ phân khu (Toàn quyền)") if role == "admin" else ", ".join(fm["allowed_zones"])
            fc1, fc2 = st.columns([4.2, 1.2])
            with fc1:
                st.markdown(
                    f"<div class='ember-card' style='padding:12px 16px; margin-bottom:8px; border-left: 4px solid {accent};'>"
                    f"<div style='display:flex; align-items:center; gap:10px; flex-wrap:wrap;'>"
                    f"<strong style='font-size:15px; color:var(--text-primary);'>{fm['name']}</strong>"
                    f"<span class='farm-id-pill'>{fm['farm_id']}</span>"
                    f"<span class='role-badge {badge_cls}'>{role}</span>"
                    f"</div>"
                    f"<div style='font-size:12.5px; color:var(--text-secondary); margin-top:4px;'>"
                    f"{tr('Admin', 'Quản trị')}: @{fm['admin_username']} · {tr('Scope', 'Phạm vi')}: {zones_txt}"
                    f"</div></div>",
                    unsafe_allow_html=True,
                )
            with fc2:
                if st.button(tr("Open", "Mở"), key=f"btn_lobby_open_{idx}_{fm['farm_id']}", type="primary", width="stretch"):
                    try:
                        _load_active_farm_into_session(manager, user["id"], fm["farm_id"])
                        st.session_state.last_action_feedback = ""
                        _rerun_app()
                    except (ValueError, LookupError, PermissionError) as exc:
                        st.error(str(exc))


def render_microsoft_style_guide(active_page: str) -> None:
    st.markdown(f"<h4 style='margin-top:0;'>{tr('Interactive Workspace Guide', 'Hướng dẫn đọc & thao tác màn hình này')}</h4>", unsafe_allow_html=True)
    if active_page == "overview":
        guide_en = (
            "1. **Top Summary Cards**: Display the four key metrics computed over **your permitted zones**: Moisture, Temperature, Crop Health, and Nitrogen.\n"
            "2. **Spatial Farm Map**: Shows only the plots you have access to by row and column.\n"
            "3. **Shared Multi-User Log**: Every command shows which teammate executed it (`actor_username`) and syncs automatically via SQLite."
        )
        guide_vi = (
            "1. **4 Thẻ Chỉ Số Đầu Trang**: Chỉ tính toán trên **các phân khu bạn được cấp quyền**: Độ ẩm, Nhiệt độ, Sức khỏe cây và Đạm.\n"
            "2. **Bản đồ Không gian Nông trại**: Chỉ hiển thị đúng các phân khu trong phạm vi quyền của bạn.\n"
            "3. **Nhật ký Đa người dùng**: Mọi lệnh đều ghi rõ ai thực hiện (`actor_username`) và tự động đồng bộ qua SQLite."
        )
        st.markdown(tr(guide_en, guide_vi))
    elif active_page == "controls":
        guide_en = (
            "1. **RBAC Zone Scope**: Farm Admin can control `ALL` or any plot. Operators can act ONLY on their granted zones. Viewers are strictly read-only.\n"
            "2. **Database Sync**: Every command updates `farms/<farm_id>.db`, increments `version`, and becomes visible to other connected users within 2 seconds."
        )
        guide_vi = (
            "1. **Phân quyền Điều khiển**: Admin điều khiển được toàn bộ (`ALL`). Operator chỉ tác động được lên các phân khu được giao. Viewer chỉ được xem.\n"
            "2. **Đồng bộ qua CSDL**: Mỗi thao tác ghi thẳng vào `farms/<farm_id>.db`, tăng `version` để người dùng khác tự thấy sau ~2 giây."
        )
        st.markdown(tr(guide_en, guide_vi))
    elif active_page == "charts":
        guide_en = (
            "1. **Permission-Scoped Trends**: Admin sees whole-farm history (`farm_telemetry`); restricted users see trends aggregated strictly from their granted plots (`zone_telemetry`)."
        )
        guide_vi = (
            "1. **Biểu đồ theo Quyền hạn**: Admin xem lịch sử toàn nông trại (`farm_telemetry`); thành viên thường chỉ xem lịch sử tính riêng từ các phân khu được giao (`zone_telemetry`)."
        )
        st.markdown(tr(guide_en, guide_vi))
    elif active_page == "sensors":
        guide_en = (
            "1. **Sampling Policy**: Configurable by Farm Admin; read-only for members.\n"
            "2. **Sensor Fault Testing**: Scoped to the plots you are permitted to inspect."
        )
        guide_vi = (
            "1. **Lịch lấy mẫu cảm biến**: Admin được quyền thay đổi chu kỳ ngày/đêm; thành viên chỉ xem.\n"
            "2. **Giả lập lỗi cảm biến**: Chỉ thao tác được trên các nút cảm biến thuộc phân khu bạn quản lý."
        )
        st.markdown(tr(guide_en, guide_vi))
    elif active_page == "admin":
        guide_en = (
            "1. **Member Permissions**: Grant `operator` or `viewer` access to teammates' usernames for specific Zone IDs.\n"
            "2. **30-Day Rolling Log Retention**: Automatically purges telemetry/command logs older than 30 days UTC and compacts SQLite via `VACUUM`.\n"
            "3. **Delete Farm**: Permanently removes the farm and its `.db` file (Admin-only)."
        )
        guide_vi = (
            "1. **Phân quyền Thành viên**: Cấp quyền `operator` hoặc `viewer` theo username cho từng phân khu cụ thể.\n"
            "2. **Tự động giữ log 30 ngày**: Xóa log quá hạn 30 ngày UTC để nhẹ CSDL và nén dung lượng bằng `VACUUM`.\n"
            "3. **Xóa Nông trại**: Chỉ Farm Admin mới có quyền xóa vĩnh viễn nông trại và file `.db`."
        )
        st.markdown(tr(guide_en, guide_vi))
    else:
        guide_en = (
            "1. **Admin Map Builder**: Load built-in layouts, generate grids, customize plots, or edit CSV tables."
        )
        guide_vi = (
            "1. **Trình tạo Bản đồ (Admin)**: Nạp bản đồ mẫu, tạo lưới mới, sửa từng ô hoặc chỉnh sửa CSV."
        )
        st.markdown(tr(guide_en, guide_vi))


def render_top_header_and_guide(active_page: str, manager: FarmManager) -> None:
    farm: Farm = st.session_state.farm
    perm: dict = st.session_state.active_farm_perm
    visible_zones: List[str] = st.session_state.visible_zones
    agg = _visible_aggregates(farm, visible_zones, perm["is_admin"])
    lang = st.session_state.get("lang", "en")
    scen_meta = SCENARIO_CATALOG.get(farm.scenario.id, SCENARIO_CATALOG["normal"])[lang]
    ver = st.session_state.get("loaded_farm_version", 1)
    meta = st.session_state.get("loaded_farm_meta", {})
    upd_by = meta.get("updated_by", "-")

    top_col1, top_col2, top_col3 = st.columns([5.0, 2.5, 2.5])
    with top_col1:
        day_phase = tr("Daytime Active Phase", "Khung giờ Ban ngày") if agg["is_daytime"] else tr("Nighttime Dormant Phase", "Khung giờ Ban đêm")
        auto_sample_min = agg["sampling_interval_min"]
        vis_zone_objs = [farm.zones[z] for z in visible_zones if z in farm.zones]
        auto_ctrl_zones = sum(1 for z in vis_zone_objs if z.actuators.auto_control_enabled)
        running_badge = f"<span class='running-shimmer'>{tr('Running', 'Đang chạy')}</span>" if st.session_state.get("auto_run", False) else ""
        header_html = (
            f"<div class='ember-header'>"
            f"<div class='ember-brand-row'>"
            f"<div class='ember-brand'>{BRAND_SVG}<h1 class='ember-brand-title'>{st.session_state.active_farm_name}</h1></div>"
            f"<div style='display:flex; align-items:center; gap:8px;'>"
            f"<span class='farm-id-pill'>DB v{ver} · @{upd_by}</span>{running_badge}</div>"
            f"</div>"
            f"<ul class='ember-status-list'>"
            f"<li><strong>{tr('Simulation Clock', 'Thời gian mô phỏng')}:</strong> {agg['timestamp']} — {day_phase}</li>"
            f"<li><strong>{tr('Weather Environment', 'Môi trường thời tiết')}:</strong> {scen_meta['title']} — {agg['air_temp_c']}°C, {agg['humidity_pct']}% RH</li>"
            f"<li><strong>{tr('Sensor Sampling Interval', 'Chu kỳ lấy mẫu cảm biến')}:</strong> {tr('Every', 'Mỗi')} {auto_sample_min} {tr('minutes', 'phút')} — {agg['samples_taken']} {tr('readings collected', 'lần đo đã ghi nhận')}</li>"
            f"<li><strong>{tr('Visible Scope & Auto-Pilot', 'Phạm vi & Tự động')}:</strong> {auto_ctrl_zones}/{max(len(vis_zone_objs), 0)} {tr('permitted plots in auto mode', 'phân khu được cấp đang chạy tự động')}</li>"
            f"</ul>"
            f"</div>"
        )
        st.markdown(header_html, unsafe_allow_html=True)

    with top_col2:
        with st.popover(tr("Interactive User Guide", "Hướng dẫn sử dụng"), width="stretch"):
            render_microsoft_style_guide(active_page)
        if st.button(tr("Sync from DB Now", "Đồng bộ CSDL ngay"), key="btn_manual_sync", width="stretch"):
            _load_active_farm_into_session(manager, st.session_state.auth_user["id"], st.session_state.active_farm_id)
            _rerun_app()

    with top_col3:
        lang_label = "Tiếng Việt" if lang == "en" else "English"
        if st.button(f"{tr('Language', 'Ngôn ngữ')}: {lang_label}", key="btn_lang_toggle", type="primary", width="stretch", help=tr("Switch interface language between English and Vietnamese.", "Chuyển đổi ngôn ngữ hiển thị giữa Tiếng Anh và Tiếng Việt.")):
            st.session_state.lang = "vi" if lang == "en" else "en"
            _rerun_app()
        render_theme_selector("ws")


def render_overview_page(manager: FarmManager) -> None:
    farm: Farm = st.session_state.farm
    perm: dict = st.session_state.active_farm_perm
    visible_zones: List[str] = st.session_state.visible_zones
    user_id: int = st.session_state.auth_user["id"]
    farm_id: str = st.session_state.active_farm_id

    if not visible_zones:
        st.warning(tr("No active plots match your permission scope. Contact the Farm Admin.", "Bạn chưa được cấp quyền phân khu nào đang hoạt động. Hãy liên hệ Admin nông trại."))
        return

    zones_flat = [farm.zones[zid].flat_summary() for zid in visible_zones if zid in farm.zones]
    if not zones_flat:
        st.warning(tr("No active plots match your permission scope.", "Không có phân khu nào khả dụng trong quyền của bạn."))
        return

    agg = _visible_aggregates(farm, visible_zones, perm["is_admin"])
    vs_text = tr("vs 1 hour ago", "so với 1 giờ trước")
    can_write = perm["role"] in ("admin", "operator")

    m_delta, m_cls = compute_delta_str("avg_soil_moisture_pct", "%", 1)
    t_delta, t_cls = compute_delta_str("air_temp_c", "°C", 1)
    h_delta, h_cls = compute_delta_str("avg_crop_health_pct", "%", 1)
    n_delta, n_cls = compute_delta_str("avg_nitrogen_mg_kg", " mg/kg", 1)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            render_kpi_card(
                tr("Average Soil Moisture", "Độ ẩm đất trung bình"),
                f"{agg['avg_soil_moisture_pct']:.1f}%",
                m_delta,
                m_cls,
                vs_text,
                accent_color="#0284C7",
            ),
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            render_kpi_card(
                tr("Air Temperature", "Nhiệt độ không khí"),
                f"{agg['air_temp_c']:.1f}°C",
                t_delta,
                t_cls,
                vs_text,
                accent_color="#EA580C",
            ),
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            render_kpi_card(
                tr("Crop Health Score", "Điểm sức khỏe cây trồng"),
                f"{agg['avg_crop_health_pct']:.1f}%",
                h_delta,
                h_cls,
                vs_text,
                accent_color="#16A34A",
            ),
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            render_kpi_card(
                tr("Soil Nitrogen Level", "Hàm lượng Đạm trong đất"),
                f"{agg['avg_nitrogen_mg_kg']:.1f} mg/kg",
                n_delta,
                n_cls,
                vs_text,
                accent_color="#0F766E",
            ),
            unsafe_allow_html=True,
        )

    left_col, right_col = st.columns([1.35, 1.0])

    with left_col:
        st.markdown(f"<div class='ember-section-title'>{tr('Spatial Farm Map', 'Bản đồ Không gian Nông trại')}</div>", unsafe_allow_html=True)
        metric_options = {
            "soil_moisture_pct": tr("Soil Moisture", "Độ ẩm đất"),
            "health_score_pct": tr("Crop Health", "Sức khỏe cây trồng"),
            "local_air_temp_c": tr("Plot Air Temperature", "Nhiệt độ phân khu"),
            "nitrogen_mg_kg": tr("Soil Nitrogen", "Đạm trong đất"),
            "soil_ph": tr("Soil pH", "Độ pH đất"),
            "elevation_m": tr("Terrain Elevation", "Cao độ địa hình"),
        }
        selected_metric = st.selectbox(
            tr("Select map layer to visualize", "Chọn lớp thông số hiển thị trên bản đồ"),
            options=list(metric_options.keys()),
            format_func=lambda k: metric_options[k],
            help=tr("Choose which physical measurement to color-code across your permitted plots.", "Chọn chỉ số vật lý để tô màu trực quan trên các phân khu được cấp quyền."),
        )

        max_r = max(z["row"] for z in zones_flat) + 1
        max_c = max(z["col"] for z in zones_flat) + 1
        z_mat = np.full((max_r, max_c), np.nan)
        text_mat = [["" for _ in range(max_c)] for _ in range(max_r)]

        unit_map = {
            "soil_moisture_pct": "%",
            "health_score_pct": "%",
            "local_air_temp_c": "°C",
            "nitrogen_mg_kg": " mg/kg",
            "soil_ph": " pH",
            "elevation_m": " m",
        }
        u_str = unit_map.get(selected_metric, "")

        for zf in zones_flat:
            r, c = zf["row"], zf["col"]
            val = float(zf[selected_metric])
            z_mat[r, c] = val
            text_mat[r][c] = f"<b>{zf['zone_id']}</b><br>{zf['crop_type']}<br>{val:.1f}{u_str}"

        pt = get_plotly_theme()
        colorscale = pt["pos_scale"] if selected_metric in ("soil_moisture_pct", "health_score_pct", "nitrogen_mg_kg") else pt["warn_scale"]
        fig_map = go.Figure(
            data=go.Heatmap(
                z=z_mat,
                text=text_mat,
                texttemplate="%{text}",
                textfont={"size": 12, "color": pt["heatmap_text"]},
                colorscale=colorscale,
                showscale=True,
                xgap=6,
                ygap=6,
                hoverinfo="text",
            )
        )
        fig_map.update_layout(
            height=320,
            margin=dict(l=20, r=20, t=16, b=20),
            paper_bgcolor=pt["paper_bg"],
            plot_bgcolor=pt["plot_bg"],
            font=dict(color=pt["font_color"], family="Inter, sans-serif", size=12),
            xaxis=dict(
                tickvals=list(range(max_c)),
                ticktext=[f"{tr('Column', 'Cột')} {c + 1}" for c in range(max_c)],
                automargin=True,
                showgrid=False,
            ),
            yaxis=dict(
                tickvals=list(range(max_r)),
                ticktext=[f"{tr('Row', 'Hàng')} {r + 1}" for r in range(max_r)],
                autorange="reversed",
                automargin=True,
                showgrid=False,
            ),
        )
        st.plotly_chart(fig_map, key="plotly_farm_map", width="stretch", config={"displayModeBar": False})

        st.markdown(
            f"<div class='ember-note'><strong>{tr('How to read this map', 'Cách đọc bản đồ')}:</strong> "
            f"{tr('Only plots within your RBAC permission scope are populated. Blank cells represent plots outside your assigned zones.', 'Bản đồ chỉ hiển thị các ô thuộc quyền hạn của bạn. Các ô trống là phân khu ngoài phạm vi được cấp.')}</div>",
            unsafe_allow_html=True,
        )

    with right_col:
        st.markdown(f"<div class='ember-section-title'>{tr('Active Farm Recommendations', 'Khuyến nghị Vận hành Nông trại')}</div>", unsafe_allow_html=True)
        fb = st.session_state.get("last_action_feedback", "")
        if fb:
            st.markdown(f"<div class='ember-feedback'>{fb}</div>", unsafe_allow_html=True)
        alerts = build_user_friendly_recommendations(zones_flat, agg, include_farm_wide=perm["is_admin"])
        actionable_ov = [a for a in alerts if a.get("action_type", "none") != "none"]
        if can_write and len(actionable_ov) > 1:
            if st.button(
                tr("Resolve All Active Alerts", "Khắc phục toàn bộ cảnh báo"),
                key="btn_resolve_all_ov",
                type="primary",
                width="stretch",
            ):
                try:
                    manager.execute_bulk_remedies(user_id, farm_id, actionable_ov)
                    _apply_mutation_result(manager, user_id, farm_id)
                    st.session_state.last_action_feedback = tr(
                        f"Resolved {len(actionable_ov)} permitted alerts & synced to DB.",
                        f"Đã khắc phục {len(actionable_ov)} cảnh báo & đồng bộ CSDL.",
                    )
                    _rerun_app()
                except (PermissionError, LookupError, ValueError) as exc:
                    st.error(str(exc))
        for idx, al in enumerate(alerts[:8]):
            sev = al["severity"]
            dot_cls = "dot-rose" if sev == "CRITICAL" else ("dot-amber" if sev == "WARNING" else "dot-green")
            card_html = (
                f"<div class='ember-card' style='padding:13px 16px; margin-bottom:6px;'>"
                f"<div style='font-size:13.5px; font-weight:600; color:var(--text-primary); margin-bottom:4px;'>"
                f"<span class='{dot_cls}'></span>{al['zone_id']} — {al['title']}</div>"
                f"<div style='font-size:12.5px; color:var(--text-secondary); margin-bottom:4px;'>{al['detail']}</div>"
                f"<div style='font-size:12px; color:var(--accent-primary); font-weight:600;'>"
                f"{tr('Recommended action', 'Hành động đề xuất')}: {al['recommendation']}</div>"
                f"</div>"
            )
            st.markdown(card_html, unsafe_allow_html=True)
            if can_write and al.get("action_type", "none") != "none":
                if st.button(
                    tr("Apply Recommended Fix", "Khắc phục ngay"),
                    key=f"fix_ov_{idx}_{al['zone_id']}_{al['action_type']}",
                    type="primary",
                    width="stretch",
                ):
                    try:
                        res = manager.execute_bulk_remedies(user_id, farm_id, [al])
                        _apply_mutation_result(manager, user_id, farm_id)
                        st.session_state.last_action_feedback = res.get("message", tr("Applied recommended fix.", "Đã áp dụng xử lý."))
                        _rerun_app()
                    except (PermissionError, LookupError, ValueError) as exc:
                        st.error(str(exc))

    st.markdown(f"<div class='ember-section-title'>{tr('Concise Zone Summary', 'Bảng Tóm tắt Trạng thái Các Phân khu')}</div>", unsafe_allow_html=True)
    rows_html = ""
    for zf in zones_flat:
        h_val = zf["health_score_pct"]
        dot = "dot-green" if h_val >= 80 else ("dot-amber" if h_val >= 60 else "dot-rose")
        rows_html += (
            f"<tr>"
            f"<td><strong>{zf['zone_id']}</strong> — {zf['zone_name']}</td>"
            f"<td>{zf['crop_type']}</td>"
            f"<td>{zf['soil_moisture_pct']:.1f}%</td>"
            f"<td>{zf['local_air_temp_c']:.1f}°C</td>"
            f"<td>{zf['nitrogen_mg_kg']:.0f} mg/kg · pH {zf['soil_ph']:.2f}</td>"
            f"<td><span class='{dot}'></span>{h_val:.1f}%</td>"
            f"</tr>"
        )
    table_html = (
        f"<div class='ember-card' style='padding:8px 14px; overflow-x:auto;'>"
        f"<table class='ember-table'>"
        f"<thead><tr>"
        f"<th>{tr('Zone', 'Phân khu')}</th>"
        f"<th>{tr('Crop', 'Cây trồng')}</th>"
        f"<th>{tr('Soil Moisture', 'Độ ẩm đất')}</th>"
        f"<th>{tr('Temperature', 'Nhiệt độ')}</th>"
        f"<th>{tr('Nutrients & pH', 'Dinh dưỡng & pH')}</th>"
        f"<th>{tr('Health', 'Sức khỏe')}</th>"
        f"</tr></thead>"
        f"<tbody>{rows_html}</tbody>"
        f"</table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)

    st.markdown(f"<div class='ember-section-title'>{tr('Recent Multi-User Activity Log (SQLite Sync)', 'Nhật ký Thao tác Đa người dùng (SQLite)')}</div>", unsafe_allow_html=True)
    cmds = st.session_state.get("recent_commands", [])[:10]
    if not cmds:
        st.markdown(f"<div class='ember-note'>{tr('No commands recorded yet in your permitted scope.', 'Chưa có thao tác nào được ghi nhận trong phạm vi quyền của bạn.')}</div>", unsafe_allow_html=True)
    else:
        cmd_rows = ""
        for c in cmds:
            cmd_rows += (
                f"<tr>"
                f"<td>{c.get('created_at', '')}</td>"
                f"<td><strong>@{c.get('actor_username', '')}</strong></td>"
                f"<td>{c.get('action', '')}</td>"
                f"<td>{c.get('target_zone', '')}</td>"
                f"<td><code>{c.get('params_json', '{}')}</code></td>"
                f"</tr>"
            )
        st.markdown(
            f"<div class='ember-card' style='padding:8px 14px; overflow-x:auto;'>"
            f"<table class='ember-table'><thead><tr>"
            f"<th>{tr('UTC Time', 'Thời gian UTC')}</th>"
            f"<th>{tr('User', 'Người dùng')}</th>"
            f"<th>{tr('Action', 'Lệnh')}</th>"
            f"<th>{tr('Zone', 'Phân khu')}</th>"
            f"<th>{tr('Params', 'Tham số')}</th>"
            f"</tr></thead><tbody>{cmd_rows}</tbody></table></div>",
            unsafe_allow_html=True,
        )


def _run_manager_action(
    manager: FarmManager,
    action: str,
    params: Optional[dict],
    target_zone: str,
    feedback_msg: str,
) -> None:
    user_id: int = st.session_state.auth_user["id"]
    farm_id: str = st.session_state.active_farm_id
    try:
        manager.execute_action(user_id, farm_id, action, params or {}, target_zone)
        _apply_mutation_result(manager, user_id, farm_id)
        st.session_state.ctrl_needs_resync = True
        st.session_state.last_action_feedback = feedback_msg
        _rerun_app()
    except (PermissionError, LookupError, ValueError) as exc:
        st.error(str(exc))


def render_controls_page(manager: FarmManager) -> None:
    farm: Farm = st.session_state.farm
    perm: dict = st.session_state.active_farm_perm
    visible_zones: List[str] = st.session_state.visible_zones
    user_id: int = st.session_state.auth_user["id"]
    farm_id: str = st.session_state.active_farm_id
    is_admin: bool = perm["is_admin"]
    can_write: bool = perm["role"] in ("admin", "operator")

    if not visible_zones:
        st.warning(tr("No active plots match your permission scope.", "Không có phân khu nào khả dụng trong phạm vi quyền của bạn."))
        return

    st.markdown(f"<div class='ember-section-title'>{tr('Farm Action Center', 'Trung tâm Điều khiển Nông trại')}</div>", unsafe_allow_html=True)

    target_options = (["ALL"] + visible_zones) if is_admin else list(visible_zones)
    target_labels = {
        z: (tr("All Plots", "Toàn bộ các phân khu") if z == "ALL" else f"{z} — {farm.zones[z].zone_name} · {farm.zones[z].crop.crop_type}")
        for z in target_options
    }
    default_target = "ALL" if is_admin else visible_zones[0]
    if "w_ctrl_target_zone" not in st.session_state or st.session_state.w_ctrl_target_zone not in target_options:
        cur_saved_target = st.session_state.get("ctrl_ui", {}).get("target_zone", default_target)
        st.session_state.w_ctrl_target_zone = cur_saved_target if cur_saved_target in target_options else default_target

    target_zone = st.selectbox(
        tr("Target Plot", "Phân khu áp dụng"),
        options=target_options,
        format_func=lambda z: target_labels[z],
        key="w_ctrl_target_zone",
        help=tr("Choose from plots allowed by your RBAC role.", "Chọn phân khu nằm trong phạm vi quyền được cấp."),
    )
    ui, did_resync = sync_controls_ui_from_farm(target_zone, visible_zones, force=(target_zone != st.session_state.get("ctrl_synced_zone")))
    ui["target_zone"] = target_zone

    climate_widget_map = {
        "w_ctrl_shade": "shade",
        "w_ctrl_rain": "rain",
        "w_ctrl_fan": "fan",
        "w_ctrl_light": "light",
        "w_ctrl_mulch": "mulch",
        "w_ctrl_mist": "mist",
        "w_ctrl_wind": "wind",
        "w_ctrl_heat": "heat",
        "w_ctrl_co2": "co2",
        "w_ctrl_auto": "auto",
    }
    for wk, uk in climate_widget_map.items():
        if did_resync or wk not in st.session_state:
            st.session_state[wk] = ui[uk]
    if "w_ctrl_irrig_liters" not in st.session_state:
        st.session_state["w_ctrl_irrig_liters"] = int(ui["irrig_liters"])
    if "w_ctrl_irrig_method" not in st.session_state:
        st.session_state["w_ctrl_irrig_method"] = ui["irrig_method"]
    if "w_ctrl_fert_preset" not in st.session_state:
        st.session_state["w_ctrl_fert_preset"] = ui["fert_preset"]

    ref_zone = farm.zones[visible_zones[0]] if target_zone == "ALL" else farm.zones[target_zone]
    zones_flat = [farm.zones[zid].flat_summary() for zid in visible_zones if zid in farm.zones]
    agg = _visible_aggregates(farm, visible_zones, is_admin)

    if target_zone == "ALL":
        disp_m = agg["avg_soil_moisture_pct"]
        disp_t = agg["air_temp_c"]
        disp_n = agg["avg_nitrogen_mg_kg"]
        disp_ph = agg["avg_soil_ph"]
        disp_ec = agg["avg_soil_ec_ds_m"]
        disp_h = agg["avg_crop_health_pct"]
        disp_d = agg["avg_disease_risk_pct"]
        target_m_range = "24–38%"
        target_t_range = "18–29°C"
    else:
        prof = get_crop_profile(ref_zone.crop.crop_type)
        disp_m = ref_zone.soil.moisture_pct
        disp_t = ref_zone.local_air_temp_c
        disp_n = ref_zone.nutrient.nitrogen_mg_kg
        disp_ph = ref_zone.nutrient.ph
        disp_ec = ref_zone.nutrient.ec_ds_m
        disp_h = ref_zone.crop.health_score_pct
        disp_d = ref_zone.crop.disease_risk_pct
        target_m_range = f"{prof.optimal_moisture_min_pct:.0f}–{prof.optimal_moisture_max_pct:.0f}%"
        target_t_range = f"{prof.optimal_temp_min_c:.0f}–{prof.optimal_temp_max_c:.0f}°C"

    st.markdown(f"<div style='font-size:12px; font-weight:600; color:var(--text-secondary); margin:6px 0 6px 0; text-transform:uppercase; letter-spacing:0.4px;'>{tr('Live Plot Telemetry & Optimal Targets', 'Thông số Trực tiếp & Ngưỡng Tối ưu')}</div>", unsafe_allow_html=True)
    s1, s2, s3, s4, s5 = st.columns(5)
    stat_items = [
        (s1, tr("Soil Moisture", "Độ ẩm đất"), f"{disp_m:.1f}%", f"{tr('Target', 'Mục tiêu')}: {target_m_range}"),
        (s2, tr("Plot Air Temp", "Nhiệt độ phân khu"), f"{disp_t:.1f}°C", f"{tr('Target', 'Mục tiêu')}: {target_t_range}"),
        (s3, tr("Soil Nitrogen", "Đạm trong đất"), f"{disp_n:.0f} mg/kg", f"{tr('Target', 'Mục tiêu')}: 95–150 mg/kg"),
        (s4, tr("Soil pH & EC", "pH & Độ mặn EC"), f"pH {disp_ph:.2f} · {disp_ec:.1f}", f"{tr('Target', 'Mục tiêu')}: pH 6.0–6.8"),
        (s5, tr("Health & Disease", "Sức khỏe & Nấm"), f"{disp_h:.0f}% · {disp_d:.0f}%", f"{tr('Target', 'Mục tiêu')}: >85% · <35%"),
    ]
    for col_obj, lbl, val_txt, tgt_txt in stat_items:
        with col_obj:
            st.markdown(
                f"<div class='ember-mini-stat'>"
                f"<div style='font-size:11.5px; color:var(--text-secondary); font-weight:500;'>{lbl}</div>"
                f"<div style='font-size:19px; font-weight:700; color:var(--text-primary); margin:2px 0;'>{val_txt}</div>"
                f"<div style='font-size:11px; color:var(--text-muted);'>{tgt_txt}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

    equip_line = (
        f"{tr('Active Equipment', 'Thiết bị hiện tại')}: "
        f"{tr('Shade', 'Lưới che')} {ref_zone.actuators.shade_pct:.0f}% · "
        f"{tr('Rain Roof', 'Mái mưa')} {ref_zone.actuators.rain_cover_pct:.0f}% · "
        f"{tr('Fan', 'Quạt')} {ref_zone.actuators.ventilation_fan_pct:.0f}% · "
        f"{tr('Mulch', 'Phủ rơm')} {'ON' if ref_zone.actuators.mulch_active else 'OFF'} · "
        f"{tr('Mist', 'Phun sương')} {'ON' if ref_zone.actuators.misting_Active else 'OFF'} · "
        f"{tr('Heater', 'Sưởi')} {'ON' if ref_zone.actuators.heater_active else 'OFF'} · "
        f"{tr('Auto-Pilot', 'Tự động')} {'ON' if ref_zone.actuators.auto_control_enabled else 'OFF'}"
    )
    st.markdown(f"<div style='font-size:12px; color:var(--text-secondary); margin-bottom:10px;'>{equip_line}</div>", unsafe_allow_html=True)

    fb = st.session_state.get("last_action_feedback", "")
    if fb:
        st.markdown(f"<div class='ember-feedback'>{fb}</div>", unsafe_allow_html=True)

    scoped_zones = zones_flat if target_zone == "ALL" else [ref_zone.flat_summary()]
    plot_alerts = build_user_friendly_recommendations(scoped_zones, agg, include_farm_wide=is_admin)
    actionable_alerts = [a for a in plot_alerts if a.get("action_type", "none") != "none"]
    if actionable_alerts:
        st.markdown(f"<div style='font-size:13px; font-weight:700; color:var(--text-primary); margin:4px 0 8px 0;'>{tr('Active Plot Alerts & 1-Click Remedies', 'Cảnh báo & Khắc phục Nhanh 1 Chạm')}</div>", unsafe_allow_html=True)
        if can_write and len(actionable_alerts) > 1:
            if st.button(
                tr("Resolve All Active Alerts", "Khắc phục toàn bộ cảnh báo"),
                key="btn_resolve_all_ctrl",
                type="primary",
                width="stretch",
            ):
                try:
                    manager.execute_bulk_remedies(user_id, farm_id, actionable_alerts)
                    _apply_mutation_result(manager, user_id, farm_id)
                    st.session_state.last_action_feedback = tr(f"Resolved {len(actionable_alerts)} alerts.", f"Đã khắc phục {len(actionable_alerts)} cảnh báo.")
                    _rerun_app()
                except (PermissionError, LookupError, ValueError) as exc:
                    st.error(str(exc))
        for idx, al in enumerate(actionable_alerts[:4]):
            a_col1, a_col2 = st.columns([3.4, 1.2])
            with a_col1:
                dot_cls = "dot-rose" if al["severity"] == "CRITICAL" else "dot-amber"
                st.markdown(
                    f"<div class='ember-card' style='padding:10px 14px; margin-bottom:8px;'>"
                    f"<div style='font-size:13px; font-weight:600; color:var(--text-primary);'><span class='{dot_cls}'></span>{al['zone_id']} — {al['title']}</div>"
                    f"<div style='font-size:12px; color:var(--accent-primary); font-weight:500; margin-top:2px;'>{al['recommendation']}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            with a_col2:
                if can_write and st.button(
                    tr("Apply Recommended Fix", "Khắc phục ngay"),
                    key=f"fix_ctrl_{idx}_{al['zone_id']}_{al['action_type']}",
                    type="primary",
                    width="stretch",
                ):
                    try:
                        res = manager.execute_bulk_remedies(user_id, farm_id, [al])
                        _apply_mutation_result(manager, user_id, farm_id)
                        st.session_state.last_action_feedback = res.get("message", tr("Applied fix.", "Đã áp dụng xử lý."))
                        _rerun_app()
                    except (PermissionError, LookupError, ValueError) as exc:
                        st.error(str(exc))

    if not can_write:
        st.info(tr("Viewer Role (Read-Only): You can monitor live telemetry and alerts for your assigned plots, but actuator controls are disabled.", "Quyền Viewer (Chỉ xem): Bạn chỉ có thể xem thông số & cảnh báo của phân khu được cấp; các nút điều khiển đã được khóa."))
        return

    col_a, col_b = st.columns(2)

    with col_a:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Watering & Soil Moisture', 'Tưới nước & Độ ẩm Đất')}</div>", unsafe_allow_html=True)
            qp1, qp2, qp3 = st.columns(3)
            with qp1:
                if st.button(tr("Light +4%", "Tưới nhẹ +4%"), width="stretch", help=tr("Apply light watering scaled to plot area.", "Tưới nhẹ tự động theo diện tích.")):
                    ui["irrig_liters"] = 250
                    st.session_state.pop("w_ctrl_irrig_liters", None)
                    try:
                        res = manager.execute_scaled_watering(user_id, farm_id, target_zone, 4.0, ui["irrig_method"])
                        _apply_mutation_result(manager, user_id, farm_id)
                        st.session_state.last_action_feedback = tr(f"Applied Light watering — {res['total_liters']:.0f} L total to {target_zone}.", f"Đã tưới nhẹ — {res['total_liters']:.0f} Lít cho {target_zone}.")
                        _rerun_app()
                    except (PermissionError, LookupError, ValueError) as exc:
                        st.error(str(exc))
            with qp2:
                if st.button(tr("Standard +8%", "Tưới vừa +8%"), width="stretch", help=tr("Apply standard watering scaled to plot area and crop target.", "Tưới vừa theo diện tích và nhu cầu cây.")):
                    ui["irrig_liters"] = 450
                    st.session_state.pop("w_ctrl_irrig_liters", None)
                    try:
                        res = manager.execute_scaled_watering(user_id, farm_id, target_zone, 8.0, ui["irrig_method"])
                        _apply_mutation_result(manager, user_id, farm_id)
                        st.session_state.last_action_feedback = tr(f"Applied Standard watering — {res['total_liters']:.0f} L total to {target_zone}.", f"Đã tưới vừa — {res['total_liters']:.0f} Lít cho {target_zone}.")
                        _rerun_app()
                    except (PermissionError, LookupError, ValueError) as exc:
                        st.error(str(exc))
            with qp3:
                if st.button(tr("Deep +14%", "Tưới đẫm +14%"), width="stretch", help=tr("Apply deep watering scaled to plot area and crop target.", "Tưới đẫm theo diện tích và nhu cầu cây.")):
                    ui["irrig_liters"] = 750
                    st.session_state.pop("w_ctrl_irrig_liters", None)
                    try:
                        res = manager.execute_scaled_watering(user_id, farm_id, target_zone, 14.0, ui["irrig_method"])
                        _apply_mutation_result(manager, user_id, farm_id)
                        st.session_state.last_action_feedback = tr(f"Applied Deep watering — {res['total_liters']:.0f} L total to {target_zone}.", f"Đã tưới đẫm — {res['total_liters']:.0f} Lít cho {target_zone}.")
                        _rerun_app()
                    except (PermissionError, LookupError, ValueError) as exc:
                        st.error(str(exc))

            irrig_liters = st.slider(
                tr("Water Volume in Liters", "Lượng nước tưới tính bằng Lít"),
                min_value=50,
                max_value=3000,
                step=50,
                key="w_ctrl_irrig_liters",
                help=tr("Amount of water drawn from the main reservoir.", "Lượng nước lấy từ bể chứa chính."),
            )
            ui["irrig_liters"] = int(irrig_liters)

            method_labels = {
                "drip": tr("Drip Irrigation — 92% root efficiency, keeps leaves dry", "Tưới nhỏ giọt — Hiệu suất thấm rễ 92%, giữ khô lá"),
                "sprinkler": tr("Overhead Sprinkler — 78% efficiency, cools canopy", "Tưới phun mưa — Hiệu suất 78%, làm mát tán lá"),
                "mist": tr("Fine Misting — Cools air by 3.2°C, raises humidity", "Phun sương mịn — Hạ nhiệt 3.2°C, tăng độ ẩm không khí"),
                "flood": tr("Surface Flood — Fast saturation for high-water crops", "Tưới tràn bề mặt — Làm ẩm nhanh trên diện rộng"),
            }
            method_keys = list(method_labels.keys())
            irrig_method = st.selectbox(
                tr("Delivery Method", "Phương pháp cấp nước"),
                options=method_keys,
                format_func=lambda m: method_labels[m],
                key="w_ctrl_irrig_method",
            )
            ui["irrig_method"] = irrig_method

            w_b1, w_b2 = st.columns(2)
            with w_b1:
                if st.button(tr("Apply Irrigation Now", "Thực hiện tưới ngay"), type="primary", width="stretch"):
                    _run_manager_action(
                        manager,
                        "irrigate",
                        {"liters": float(irrig_liters), "method": irrig_method},
                        target_zone,
                        tr(f"Irrigated {target_zone} with {irrig_liters} L via {irrig_method}.", f"Đã tưới {irrig_liters} Lít qua {irrig_method} cho {target_zone}."),
                    )
            with w_b2:
                if st.button(tr("Drain Excess Water", "Thoát nước úng"), width="stretch", help=tr("Closes rain roof 100%, boosts ventilation, and drains excess soil moisture.", "Đóng mái che mưa 100%, bật quạt và xả bớt nước ngập úng.")):
                    _run_manager_action(
                        manager,
                        "drain_excess_water",
                        {},
                        target_zone,
                        tr(f"Drained excess water & closed rain roof in {target_zone}.", f"Đã thoát nước dư thừa & đóng mái che tại {target_zone}."),
                    )
            if is_admin:
                if st.button(tr("Refill Water Tank", "Bơm đầy bể chứa"), width="stretch", help=tr("Admin-only: Refill the main irrigation reservoir by +40,000 Liters.", "Chỉ Admin: Bơm bổ sung +40,000 Lít nước vào bể chứa chính.")):
                    _run_manager_action(
                        manager,
                        "refill_reservoir",
                        {"liters": 40000.0},
                        "ALL",
                        tr("Refilled main water reservoir by +40,000 L.", "Đã bơm bổ sung +40,000 Lít nước vào bể chứa."),
                    )

        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Nutrients, pH & Disease Protection', 'Dinh dưỡng, Độ pH & Phòng trừ Bệnh')}</div>", unsafe_allow_html=True)
            preset_labels = {
                "npk_balanced": tr("Balanced Growth 20-20-20", "Phân NPK Cân bằng 20-20-20"),
                "nitrogen_boost": tr("Leafy Nitrogen Boost 30-10-10", "Phân Thúc Chồi Lá Giàu Đạm 30-10-10"),
                "bloom_pk": tr("Flowering & Fruit Boost 10-30-25", "Phân Kích Hoa & Đậu Quả 10-30-25"),
                "organic_compost": tr("Slow-Release Organic Compost", "Phân Hữu cơ Vi sinh Bền đất"),
            }
            preset_keys = list(preset_labels.keys())
            selected_preset = st.selectbox(
                tr("Fertilizer Formula", "Công thức phân bón"),
                options=preset_keys,
                format_func=lambda k: preset_labels[k],
                key="w_ctrl_fert_preset",
            )
            ui["fert_preset"] = selected_preset

            f_b1, f_b2 = st.columns(2)
            with f_b1:
                if st.button(tr("Apply Fertilizer Formula", "Bón phân theo công thức"), type="primary", width="stretch"):
                    _run_manager_action(
                        manager,
                        "fertilize",
                        {"preset_id": selected_preset},
                        target_zone,
                        tr(f"Applied {preset_labels[selected_preset]} to {target_zone}.", f"Đã bón {preset_labels[selected_preset]} cho {target_zone}."),
                    )
            with f_b2:
                if st.button(tr("Spray Bio-Fungicide", "Phun chế phẩm trừ nấm"), width="stretch", help=tr("Cuts leaf fungal disease risk by 78% immediately.", "Giảm ngay 78% nguy cơ bệnh nấm hại lá.")):
                    _run_manager_action(
                        manager,
                        "apply_fungicide",
                        {},
                        target_zone,
                        tr(f"Sprayed Bio-Fungicide on {target_zone}.", f"Đã phun chế phẩm trừ nấm sinh học cho {target_zone}."),
                    )

            p_col1, p_col2, p_col3 = st.columns(3)
            with p_col1:
                if st.button(tr("Add Lime ↑ pH", "Bón Vôi ↑ pH"), width="stretch", help=tr("Raises acidic soil pH by adding agricultural limestone.", "Nâng độ pH cho đất bị chua bằng vôi nông nghiệp.")):
                    _run_manager_action(
                        manager,
                        "adjust_ph",
                        {"lime_kg": 3.0, "sulfur_kg": 0.0},
                        target_zone,
                        tr(f"Added Lime to raise soil pH in {target_zone}.", f"Đã bón Vôi nâng pH cho {target_zone}."),
                    )
            with p_col2:
                if st.button(tr("Add Sulfur ↓ pH", "Bón Lưu huỳnh ↓ pH"), width="stretch", help=tr("Lowers alkaline soil pH toward the optimal 6.0-6.8 range.", "Hạ độ pH cho đất kiềm về ngưỡng tối ưu 6.0-6.8.")):
                    _run_manager_action(
                        manager,
                        "adjust_ph",
                        {"lime_kg": 0.0, "sulfur_kg": 2.5},
                        target_zone,
                        tr(f"Added Sulfur to lower soil pH in {target_zone}.", f"Đã bón Lưu huỳnh hạ pH cho {target_zone}."),
                    )
            with p_col3:
                if st.button(tr("Flush Soil Salt", "Rửa mặn đất"), width="stretch", help=tr("Washes excess dissolved salts out of the root zone.", "Xả nước đẩy lượng muối tích tụ ra khỏi vùng rễ.")):
                    _run_manager_action(
                        manager,
                        "flush_salinity",
                        {"liters": 900.0},
                        target_zone,
                        tr(f"Flushed root-zone salts in {target_zone}.", f"Đã rửa mặn vùng rễ cho {target_zone}."),
                    )

    with col_b:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Covers & Microclimate', 'Che chắn & Điều hòa Vi khí hậu')}</div>", unsafe_allow_html=True)
            shade_val = st.slider(
                tr("Sun Shade Net Coverage %", "Mức kéo lưới che nắng %"),
                min_value=0,
                max_value=90,
                step=5,
                key="w_ctrl_shade",
                help=tr("Reduces intense sunlight, cools leaf temperature, and slows water loss.", "Giảm bức xạ nắng gắt, hạ nhiệt độ tán lá và giảm bốc hơi nước."),
            )
            rain_val = st.slider(
                tr("Retractable Rain Roof %", "Mức đóng mái che mưa %"),
                min_value=0,
                max_value=100,
                step=10,
                key="w_ctrl_rain",
                help=tr("Blocks heavy rain from flooding soil and washing away nutrients.", "Ngăn mưa lớn gây ngập úng vùng rễ và rửa trôi phân bón."),
            )
            fan_val = st.slider(
                tr("Ventilation Fan Speed %", "Tốc độ quạt thông gió %"),
                min_value=0,
                max_value=100,
                step=10,
                key="w_ctrl_fan",
                help=tr("Circulates air to cool the plot and dry wet leaves to stop fungal growth.", "Tăng lưu thông gió giúp hạ nhiệt và làm khô lá để ngừa bệnh nấm."),
            )
            light_val = st.slider(
                tr("Supplemental Grow Light", "Cường độ đèn quang hợp bổ sung"),
                min_value=0,
                max_value=500,
                step=50,
                key="w_ctrl_light",
                help=tr("Provides artificial photosynthetic light during cloudy days or evening hours.", "Bổ sung ánh sáng nhân tạo giúp cây quang hợp khi trời âm u."),
            )

            t_col1, t_col2 = st.columns(2)
            with t_col1:
                mulch_on = st.toggle(tr("Surface Mulch Cover", "Phủ rơm giữ ẩm gốc"), key="w_ctrl_mulch")
                mist_on = st.toggle(tr("Cooling Mist Nozzles", "Béc phun sương làm mát"), key="w_ctrl_mist")
                wind_on = st.toggle(tr("Perimeter Windbreak Net", "Lưới chắn gió quanh vườn"), key="w_ctrl_wind")
            with t_col2:
                heat_on = st.toggle(tr("Frost Protection Heater", "Máy sưởi chống rét"), key="w_ctrl_heat")
                co2_on = st.toggle(tr("CO2 Growth Enrichment", "Bổ sung khí CO2"), key="w_ctrl_co2")
                auto_on = st.toggle(
                    tr("Automatic Smart Control", "Chế độ tự động thông minh"),
                    key="w_ctrl_auto",
                    help=tr("When ON, the farm autopilot automatically adjusts irrigation, shade, fans, and misting during simulation ticks.", "Khi BẬT, hệ thống tự động điều chỉnh tưới, lưới che, quạt và phun sương theo thời tiết."),
                )

            ui["shade"] = int(shade_val)
            ui["rain"] = int(rain_val)
            ui["fan"] = int(fan_val)
            ui["light"] = int(light_val)
            ui["mulch"] = bool(mulch_on)
            ui["mist"] = bool(mist_on)
            ui["wind"] = bool(wind_on)
            ui["heat"] = bool(heat_on)
            ui["co2"] = bool(co2_on)
            ui["auto"] = bool(auto_on)

            if st.button(tr("Save Climate Settings", "Áp dụng cài đặt vi khí hậu"), type="primary", width="stretch"):
                try:
                    manager.execute_action_batch(
                        user_id,
                        farm_id,
                        actions=[
                            ("set_auto_control", {"enabled": auto_on}),
                            ("set_shade", {"shade_pct": float(shade_val)}),
                            ("set_rain_cover", {"rain_cover_pct": float(rain_val)}),
                            ("set_ventilation", {"fan_pct": float(fan_val)}),
                            ("set_grow_light", {"grow_light_umol": float(light_val)}),
                            ("set_mulch", {"active": mulch_on}),
                            ("set_windbreak", {"active": wind_on}),
                            ("set_misting", {"active": mist_on}),
                            ("set_heater", {"active": heat_on, "boost_c": 8.0 if heat_on else 0.0}),
                            ("set_co2", {"active": co2_on}),
                        ],
                        target_zone=target_zone,
                    )
                    _apply_mutation_result(manager, user_id, farm_id)
                    st.session_state.last_action_feedback = tr(f"Saved microclimate & cover settings for {target_zone}.", f"Đã lưu cài đặt vi khí hậu cho {target_zone}.")
                    _rerun_app()
                except (PermissionError, LookupError, ValueError) as exc:
                    st.error(str(exc))


def render_charts_page(manager: FarmManager) -> None:
    farm: Farm = st.session_state.farm
    perm: dict = st.session_state.active_farm_perm
    visible_zones: List[str] = st.session_state.visible_zones
    user_id: int = st.session_state.auth_user["id"]
    farm_id: str = st.session_state.active_farm_id

    if not visible_zones:
        st.warning(tr("No active plots match your permission scope.", "Không có phân khu nào khả dụng trong phạm vi quyền của bạn."))
        return

    if perm["is_admin"]:
        scope_options = ["ALL"] + visible_zones
    elif len(visible_zones) > 1:
        scope_options = ["PERMITTED_ALL"] + visible_zones
    else:
        scope_options = list(visible_zones)

    if st.session_state.get("w_charts_scope") not in scope_options:
        st.session_state.w_charts_scope = scope_options[0]

    def _fmt_scope(opt: str) -> str:
        if opt == "ALL":
            return tr("All Farm Zones (Whole Farm)", "Toàn bộ các phân khu (Cả nông trại)")
        if opt == "PERMITTED_ALL":
            return tr(
                f"All Permitted Zones ({len(visible_zones)})",
                f"Tất cả phân khu được cấp ({len(visible_zones)})",
            )
        crop_lbl = farm.zones[opt].crop.crop_type.title() if opt in farm.zones else ""
        return f"{opt} — {crop_lbl}" if crop_lbl else opt

    hdr_c1, hdr_c2 = st.columns([2.2, 1.3])
    with hdr_c1:
        st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Agronomic Trends & Interpretation', 'Biểu đồ Diễn biến & Giải thích Ý nghĩa')}</div>", unsafe_allow_html=True)
    with hdr_c2:
        selected_scope = st.selectbox(
            tr("Chart Data Scope", "Phạm vi dữ liệu biểu đồ"),
            options=scope_options,
            format_func=_fmt_scope,
            key="w_charts_scope",
        )

    try:
        hist = manager.get_scoped_history(user_id, farm_id, zone_scope=selected_scope, limit=288)
    except Exception as exc:
        st.error(tr(f"Cannot load scoped chart history: {exc}", f"Không thể tải dữ liệu biểu đồ theo phạm vi: {exc}"))
        return

    if selected_scope == "ALL":
        scope_desc = tr("Scope: All Farm Zones (Farm Admin)", "Phạm vi dữ liệu: Toàn bộ các phân khu (Farm Admin)")
    elif selected_scope == "PERMITTED_ALL":
        scope_desc = tr(
            f"Scope: Aggregated from your permitted zones only ({', '.join(visible_zones)})",
            f"Phạm vi dữ liệu: Chỉ tính từ các phân khu bạn được cấp ({', '.join(visible_zones)})",
        )
    else:
        crop_lbl = farm.zones[selected_scope].crop.crop_type.title() if selected_scope in farm.zones else ""
        crop_suffix = f" ({crop_lbl})" if crop_lbl else ""
        scope_desc = tr(
            f"Scope: Individual Zone {selected_scope}{crop_suffix}",
            f"Phạm vi dữ liệu: Riêng phân khu {selected_scope}{crop_suffix}",
        )
    st.caption(scope_desc)

    if not hist:
        st.info(tr("No telemetry history available yet for the selected scope.", "Chưa có dữ liệu lịch sử cho phạm vi bạn đã chọn."))
        return

    df = pd.DataFrame(hist)
    if "timestamp" in df.columns:
        ts_str = df["timestamp"].astype(str)
        x_time = ts_str.str.slice(5, 16) if ts_str.str.slice(0, 10).nunique() > 1 else ts_str.str.slice(11, 16)
    else:
        x_time = list(range(len(df)))
    pt = get_plotly_theme()
    common_layout = dict(
        height=260,
        margin=dict(l=46, r=24, t=38, b=40),
        paper_bgcolor=pt["paper_bg"],
        plot_bgcolor=pt["plot_bg"],
        font=dict(color=pt["font_color"], size=11),
        legend=dict(orientation="h", y=1.14, x=0),
    )

    c1, c2 = st.columns(2)

    with c1:
        m_delta, m_cls = compute_delta_str("avg_soil_moisture_pct", "%", 1, hist=hist)
        curr_m = float(df["avg_soil_moisture_pct"].iloc[-1])
        st.markdown(
            f"<div class='ember-card' style='margin-bottom:6px;'>"
            f"<div class='ember-kpi-label'>{tr('Root-Zone Soil Moisture & Water Demand', 'Độ ẩm đất vùng rễ & Nhu cầu thoát hơi nước')}</div>"
            f"<div class='ember-kpi-value'>{curr_m:.1f}%</div>"
            f"<div class='ember-kpi-delta'><span class='{m_cls}'>{m_delta}</span> <span class='delta-muted'>{tr('vs 1 hour ago', 'so với 1 giờ trước')}</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        fig1 = go.Figure()
        fig1.add_trace(
            go.Scatter(
                x=x_time,
                y=df["avg_soil_moisture_pct"],
                name=tr("Soil Moisture %", "Độ ẩm đất %"),
                mode="lines",
                line=dict(color=pt["moisture_line"], width=2.6, shape="spline"),
                fill="tozeroy",
                fillcolor=pt["moisture_fill"],
            )
        )
        fig1.add_hline(y=24.0, line_dash="dot", line_color=pt["soil_temp_line"])
        fig1.update_layout(
            **common_layout,
            xaxis=dict(showgrid=False, automargin=True, nticks=6, color=pt["axis_color"]),
            yaxis=dict(gridcolor=pt["grid_color"], automargin=True, title="%", color=pt["axis_color"]),
        )
        st.plotly_chart(fig1, key="plotly_chart_moisture", width="stretch", config={"displayModeBar": False})
        m_meaning = tr(
            "What this means: Rising moisture indicates recent irrigation or rainfall soaking into the root zone. If the curve drops below 22%, plant roots struggle to absorb water and growth slows down.",
            "Ý nghĩa thông số: Đường biểu đồ đi lên cho thấy nước tưới hoặc nước mưa đang thấm vào vùng rễ. Nếu đường này tụt xuống dưới 22%, rễ cây bắt đầu thiếu nước và giảm tốc độ sinh trưởng.",
        )
        st.markdown(f"<div class='ember-note'>{m_meaning}</div>", unsafe_allow_html=True)

    with c2:
        t_delta, t_cls = compute_delta_str("air_temp_c", "°C", 1, hist=hist)
        curr_t = float(df["air_temp_c"].iloc[-1])
        st.markdown(
            f"<div class='ember-card' style='margin-bottom:6px;'>"
            f"<div class='ember-kpi-label'>{tr('Air Temperature & Soil Thermal Lag', 'Nhiệt độ không khí & Độ trễ nhiệt của đất')}</div>"
            f"<div class='ember-kpi-value'>{curr_t:.1f}°C</div>"
            f"<div class='ember-kpi-delta'><span class='{t_cls}'>{t_delta}</span> <span class='delta-muted'>{tr('vs 1 hour ago', 'so với 1 giờ trước')}</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        fig2 = go.Figure()
        fig2.add_trace(
            go.Scatter(
                x=x_time,
                y=df["air_temp_c"],
                name=tr("Air Temp °C", "Nhiệt độ khí °C"),
                mode="lines",
                line=dict(color=pt["temp_line"], width=2.4, shape="spline"),
            )
        )
        fig2.add_trace(
            go.Scatter(
                x=x_time,
                y=df["avg_soil_temp_c"],
                name=tr("Soil Temp °C", "Nhiệt độ đất °C"),
                mode="lines",
                line=dict(color=pt["soil_temp_line"], width=2.2, dash="dash", shape="spline"),
            )
        )
        fig2.update_layout(
            **common_layout,
            xaxis=dict(showgrid=False, automargin=True, nticks=6, color=pt["axis_color"]),
            yaxis=dict(gridcolor=pt["grid_color"], automargin=True, title="°C", color=pt["axis_color"]),
        )
        st.plotly_chart(fig2, key="plotly_chart_temp", width="stretch", config={"displayModeBar": False})
        t_meaning = tr(
            "What this means: Air temperature peaks in early afternoon, while soil warms and cools more slowly. If air temperature exceeds 32°C, deploy the shade net or cooling mist.",
            "Ý nghĩa thông số: Nhiệt độ không khí đạt đỉnh vào đầu giờ chiều, trong khi nhiệt độ đất biến đổi chậm hơn nhờ độ ẩm giữ nhiệt. Khi nhiệt độ vượt 32°C, nên kéo lưới che nắng hoặc bật phun sương.",
        )
        st.markdown(f"<div class='ember-note'>{t_meaning}</div>", unsafe_allow_html=True)

    c3, c4 = st.columns(2)

    with c3:
        n_delta, n_cls = compute_delta_str("avg_nitrogen_mg_kg", " mg/kg", 1, hist=hist)
        curr_n = float(df["avg_nitrogen_mg_kg"].iloc[-1])
        st.markdown(
            f"<div class='ember-card' style='margin-bottom:6px;'>"
            f"<div class='ember-kpi-label'>{tr('Macronutrient Levels: Nitrogen, Phosphorus, Potassium', 'Hàm lượng Dinh dưỡng Đa lượng N - P - K')}</div>"
            f"<div class='ember-kpi-value'>{curr_n:.1f} mg/kg N</div>"
            f"<div class='ember-kpi-delta'><span class='{n_cls}'>{n_delta}</span> <span class='delta-muted'>{tr('vs 1 hour ago', 'so với 1 giờ trước')}</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        fig3 = go.Figure()
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_nitrogen_mg_kg"], name="Nitrogen", mode="lines", line=dict(color=pt["n_line"], width=2.4, shape="spline")))
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_potassium_mg_kg"], name="Potassium", mode="lines", line=dict(color=pt["k_line"], width=2.0, shape="spline")))
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_phosphorus_mg_kg"], name="Phosphorus", mode="lines", line=dict(color=pt["p_line"], width=2.0, shape="spline")))
        fig3.update_layout(
            **common_layout,
            xaxis=dict(showgrid=False, automargin=True, nticks=6, color=pt["axis_color"]),
            yaxis=dict(gridcolor=pt["grid_color"], automargin=True, title="mg/kg", color=pt["axis_color"]),
        )
        st.plotly_chart(fig3, key="plotly_chart_npk", width="stretch", config={"displayModeBar": False})
        n_meaning = tr(
            "What this means: Gradual decline shows healthy root nutrient uptake during daylight. A sudden drop indicates heavy rain or over-watering is washing nitrogen deeper underground.",
            "Ý nghĩa thông số: Đường biểu đồ giảm nhẹ đều đặn thể hiện cây đang hấp thụ dinh dưỡng tốt vào ban ngày. Nếu giảm đột ngột là do mưa lớn hoặc tưới quá đẫm làm rửa trôi phân bón.",
        )
        st.markdown(f"<div class='ember-note'>{n_meaning}</div>", unsafe_allow_html=True)

    with c4:
        h_delta, h_cls = compute_delta_str("avg_crop_health_pct", "%", 1, hist=hist)
        curr_h = float(df["avg_crop_health_pct"].iloc[-1])
        st.markdown(
            f"<div class='ember-card' style='margin-bottom:6px;'>"
            f"<div class='ember-kpi-label'>{tr('Crop Health & Fungal Disease Risk', 'Sức khỏe Cây trồng & Nguy cơ Bệnh nấm')}</div>"
            f"<div class='ember-kpi-value'>{curr_h:.1f}%</div>"
            f"<div class='ember-kpi-delta'><span class='{h_cls}'>{h_delta}</span> <span class='delta-muted'>{tr('vs 1 hour ago', 'so với 1 giờ trước')}</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        fig4 = go.Figure()
        fig4.add_trace(go.Scatter(x=x_time, y=df["avg_crop_health_pct"], name=tr("Crop Health %", "Sức khỏe cây %"), mode="lines", line=dict(color=pt["health_line"], width=2.5, shape="spline")))
        fig4.add_trace(go.Scatter(x=x_time, y=df["avg_disease_risk_pct"], name=tr("Disease Risk %", "Nguy cơ nấm %"), mode="lines", line=dict(color=pt["disease_line"], width=2.0, dash="dot", shape="spline")))
        fig4.update_layout(
            **common_layout,
            xaxis=dict(showgrid=False, automargin=True, nticks=6, color=pt["axis_color"]),
            yaxis=dict(gridcolor=pt["grid_color"], automargin=True, title="%", color=pt["axis_color"]),
        )
        st.plotly_chart(fig4, key="plotly_chart_health", width="stretch", config={"displayModeBar": False})
        h_meaning = tr(
            "What this means: When Disease Risk climbs above 35%, leaves have remained wet and humid for too long. Run ventilation fans or apply bio-fungicide to protect Crop Health.",
            "Ý nghĩa thông số: Khi đường Nguy cơ nấm tăng vượt 35%, bề mặt lá đang bị ướt và ẩm kéo dài. Hãy bật quạt thông gió hoặc phun chế phẩm sinh học để bảo vệ sức khỏe cây.",
        )
        st.markdown(f"<div class='ember-note'>{h_meaning}</div>", unsafe_allow_html=True)


def render_sensor_settings_page(manager: FarmManager) -> None:
    farm: Farm = st.session_state.farm
    perm: dict = st.session_state.active_farm_perm
    visible_zones: List[str] = st.session_state.visible_zones
    user_id: int = st.session_state.auth_user["id"]
    farm_id: str = st.session_state.active_farm_id
    is_admin: bool = perm["is_admin"]
    can_write: bool = perm["role"] in ("admin", "operator")

    if not visible_zones:
        st.warning(tr("No active plots match your permission scope.", "Không có phân khu nào khả dụng trong phạm vi quyền của bạn."))
        return

    suite: AdaptiveSensorSuite = st.session_state.sensor_suite
    pol = farm.sampling_policy

    st.markdown(f"<div class='ember-section-title'>{tr('Sensor Sampling Schedule & Operating Cost', 'Cài đặt Chu kỳ Lấy mẫu Cảm biến & Chi phí Vận hành')}</div>", unsafe_allow_html=True)

    left_col, right_col = st.columns([1.15, 1.0])

    with left_col:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Day & Night Sampling Intervals', 'Chu kỳ đo theo khung giờ Sáng, Tối và Đêm')}</div>", unsafe_allow_html=True)
            mode_map = {
                "adaptive_diurnal": tr("Adaptive Schedule — Faster in morning and day, slower at night", "Lịch thích nghi — Đo nhanh ban ngày, giãn chu kỳ ban đêm"),
                "fixed_10min": tr("Fixed Schedule — Every 10 minutes all day and night", "Lịch cố định — Đo mỗi 10 phút suốt ngày đêm"),
            }
            sel_mode = st.selectbox(
                tr("Sampling Strategy", "Chế độ hoạt động cảm biến"),
                options=list(mode_map.keys()),
                index=0 if pol.mode == "adaptive_diurnal" else 1,
                format_func=lambda k: mode_map[k],
                disabled=not is_admin,
            )
            day_int = st.slider(
                tr("Morning & Daytime Interval: 06:00 to 18:00, in minutes", "Chu kỳ đo Ban ngày từ 06:00 đến 18:00, tính bằng phút"),
                min_value=5,
                max_value=30,
                value=int(pol.morning_day_interval_minutes),
                step=5,
                disabled=not is_admin,
                help=tr("Morning and daytime sunlight causes rapid changes in temperature and soil moisture, requiring frequent 10-minute readings.", "Buổi sáng và ban ngày nắng lên làm nhiệt độ và độ ẩm biến đổi nhanh, cần đo mỗi 10 phút để theo dõi sát."),
            )
            eve_int = st.slider(
                tr("Evening Transition Interval: 18:00 to 22:00, in minutes", "Chu kỳ đo Buổi tối từ 18:00 đến 22:00, tính bằng phút"),
                min_value=10,
                max_value=60,
                value=int(pol.evening_interval_minutes),
                step=10,
                disabled=not is_admin,
                help=tr("After sunset, plants stop transpiring and temperature cools gradually.", "Sau khi tắt nắng, cây giảm thoát hơi nước và nhiệt độ hạ dần đều."),
            )
            night_int = st.slider(
                tr("Nighttime Dormant Interval: 22:00 to 06:00, in minutes", "Chu kỳ đo Ban đêm từ 22:00 đến 06:00, tính bằng phút"),
                min_value=15,
                max_value=120,
                value=int(pol.night_interval_minutes),
                step=15,
                disabled=not is_admin,
                help=tr("At night, farm conditions are stable. Longer intervals save sensor battery and operating costs.", "Ban đêm môi trường ổn định, giãn chu kỳ đo lên 60 phút giúp tiết kiệm pin cảm biến và chi phí."),
            )
            if is_admin:
                if st.button(tr("Apply Sampling Schedule", "Lưu lịch lấy mẫu cảm biến"), type="primary", width="stretch"):
                    try:
                        manager.execute_action(
                            user_id,
                            farm_id,
                            "set_sampling_policy",
                            {
                                "mode": sel_mode,
                                "morning_day_interval_minutes": day_int,
                                "evening_interval_minutes": eve_int,
                                "night_interval_minutes": night_int,
                            },
                            target_zone="ALL",
                        )
                        _apply_mutation_result(manager, user_id, farm_id)
                        st.session_state.last_action_feedback = tr("Updated sampling schedule & synced to DB.", "Đã lưu lịch lấy mẫu & đồng bộ CSDL.")
                        _rerun_app()
                    except (PermissionError, LookupError, ValueError) as exc:
                        st.error(str(exc))
            else:
                st.caption(tr("Sampling schedule is managed by the Farm Admin.", "Lịch lấy mẫu toàn nông trại do Admin quản lý."))

        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Sensor Reliability & Fault Simulation', 'Giả lập Độ tin cậy & Lỗi Cảm biến')}</div>", unsafe_allow_html=True)
            z_target = st.selectbox(
                tr("Select Plot Sensor Node", "Chọn nút cảm biến tại phân khu"),
                options=list(visible_zones),
                key="w_sens_target_zone",
            )
            fault_labels = {
                "none": tr("Normal Operation — Accurate readings", "Hoạt động bình thường — Tín hiệu chuẩn"),
                "dropout": tr("Signal Dropout — Sensor temporarily disconnects", "Mất kết nối — Cảm biến mất tín hiệu tạm thời"),
                "spike": tr("Sudden Spike — Abnormal reading jump", "Nhiễu đột biến — Số đo nhảy vọt bất thường"),
                "stuck": tr("Frozen Reading — Sensor stuck at old value", "Kẹt số đo — Cảm biến đứng yên ở giá trị cũ"),
                "high_noise": tr("High Interference — Fluctuating noisy signal", "Nhiễu cao — Tín hiệu dao động mạnh"),
            }
            f_mode = st.selectbox(
                tr("Simulated Condition", "Tình trạng cảm biến muốn thử nghiệm"),
                options=list(fault_labels.keys()),
                format_func=lambda k: fault_labels[k],
                disabled=not can_write,
            )
            if can_write:
                if st.button(tr("Apply Sensor Condition", "Áp dụng trạng thái cảm biến"), width="stretch"):
                    suite.set_zone_fault(z_target, f_mode, magnitude=12.0)
                    snap = {
                        "timestamp": farm.current_timestamp_iso(),
                        "sim_minute": farm.sim_minute,
                        "sampling_interval_minutes": farm.sampling_policy.get_interval_minutes(farm.environment.hour_of_day)[0],
                        "sampling_window_label": farm.sampling_policy.get_interval_minutes(farm.environment.hour_of_day)[1],
                        "sensor_sampled_this_tick": True,
                        "scenario": farm.scenario.to_dict(),
                        "environment": farm.environment.to_dict(),
                        "zones": {zid: farm.zones[zid].flat_summary() for zid in visible_zones if zid in farm.zones},
                    }
                    sample = suite.sample_farm(snap, force=True)
                    if sample is not None:
                        st.session_state.sensor_log.append(sample)
                        st.session_state.sensor_log = st.session_state.sensor_log[-60:]
                    _rerun_app()

    with right_col:
        econ = compute_adaptive_sampling_economics(
            num_zones=len(visible_zones),
            morning_interval_min=day_int,
            evening_interval_min=eve_int,
            night_interval_min=night_int,
            morning_hours=12.0,
            evening_hours=4.0,
            night_hours=8.0,
        )
        k1, k2 = st.columns(2)
        with k1:
            st.markdown(
                render_kpi_card(
                    tr("Daily Readings per Plot", "Số lần đo mỗi ngày"),
                    f"{econ['adaptive_samples_per_zone_day']}",
                    f"-{econ['fixed_10m_samples_per_zone_day'] - econ['adaptive_samples_per_zone_day']} ↓",
                    "delta-pos",
                    tr("vs 144 fixed readings", "so với 144 lần đo cố định"),
                ),
                unsafe_allow_html=True,
            )
        with k2:
            st.markdown(
                render_kpi_card(
                    tr("Battery & Operating Cost Saved", "Tiết kiệm Pin & Chi phí"),
                    f"{econ['bandwidth_and_battery_saved_pct']:.1f}%",
                    f"${econ['iaas_always_on_pod_monthly_usd'] - econ['faas_adaptive_monthly_usd']:.2f}/mo",
                    "delta-pos",
                    tr("estimated monthly savings", "tiết kiệm ước tính mỗi tháng"),
                ),
                unsafe_allow_html=True,
            )

        hours_24 = list(range(24))
        cadence_vals = [day_int if 6 <= h < 18 else (eve_int if 18 <= h < 22 else night_int) for h in hours_24]
        pt = get_plotly_theme()
        fig_s = go.Figure()
        fig_s.add_trace(
            go.Bar(
                x=[f"{h:02d}:00" for h in hours_24],
                y=[60.0 / v for v in cadence_vals],
                name=tr("Readings per Hour", "Số lần đo mỗi giờ"),
                marker_color=[pt["bar_day"] if 6 <= h < 18 else (pt["bar_eve"] if 18 <= h < 22 else pt["bar_night"]) for h in hours_24],
            )
        )
        fig_s.update_layout(
            height=260,
            margin=dict(l=42, r=20, t=22, b=38),
            paper_bgcolor=pt["paper_bg"],
            plot_bgcolor=pt["plot_bg"],
            font=dict(color=pt["font_color"], size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=8, title=tr("Hour of Day", "Giờ trong ngày"), color=pt["axis_color"]),
            yaxis=dict(gridcolor=pt["grid_color"], automargin=True, title=tr("Readings / Hour", "Số lần đo / Giờ"), color=pt["axis_color"]),
        )
        st.plotly_chart(fig_s, key="plotly_sensor_cadence", width="stretch", config={"displayModeBar": False})
        st.markdown(
            f"<div class='ember-note'><strong>{tr('Cost & Efficiency Summary', 'Tóm tắt Hiệu quả Chi phí')}:</strong> "
            f"{tr('Taking 6 readings per hour during daylight captures every temperature and moisture shift, while slowing to 1-2 readings per hour at night cuts unnecessary sensor activity by nearly 40%.', 'Đo 6 lần mỗi giờ vào ban ngày giúp bắt kịp mọi biến động nắng nóng và độ ẩm, trong khi giảm xuống 1-2 lần mỗi giờ vào ban đêm giúp cắt giảm gần 40% hao phí pin và chi phí vận hành.')}</div>",
            unsafe_allow_html=True,
        )


def render_map_generator_page(manager: FarmManager) -> None:
    farm: Farm = st.session_state.farm
    perm: dict = st.session_state.active_farm_perm
    user_id: int = st.session_state.auth_user["id"]
    farm_id: str = st.session_state.active_farm_id

    if not perm["is_admin"]:
        st.error(tr("Only the Farm Admin can access Map Generator.", "Chỉ Farm Admin mới được phép truy cập Trình Tạo Bản đồ."))
        return

    st.markdown(f"<div class='ember-section-title'>{tr('Easy Farm Map Builder & Visual Plot Customizer', 'Trình Tạo Bản đồ Nông trại & Tùy chỉnh Trực quan')}</div>", unsafe_allow_html=True)

    fb = st.session_state.get("last_action_feedback", "")
    if fb:
        st.markdown(f"<div class='ember-feedback'>{fb}</div>", unsafe_allow_html=True)

    col1, col2 = st.columns(2)
    with col1:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('1. Ready-Made Farm Layouts', '1. Chọn Bản đồ Mẫu Tích hợp Sẵn')}</div>", unsafe_allow_html=True)
            preset_maps = {
                "default_farm_map.csv": tr("Standard 9-Plot Mixed Farm — 3x3 Balanced Grid", "Nông trại Đa canh 9 Phân khu Chuẩn — Lưới 3x3"),
                "highland_terraced_farm.csv": tr("Terraced Hillside Farm — 3x3 Sloped Elevation", "Nông trại Bậc thang Đồi dốc — Lưới 3x3 có Cao độ"),
                "greenhouse_hydro_farm.csv": tr("High-Tech Hydroponic Greenhouse — 2x4 Protected Grid", "Nhà kính Thủy canh Công nghệ cao — Lưới 2x4"),
            }
            preset_desc = {
                "default_farm_map.csv": tr("Balanced outdoor farm with coffee, tomato, bell pepper, strawberry, lettuce, cucumber, melon, herbs, and rice paddy.", "Nông trại ngoài trời đa dạng 9 loại cây trồng với các thông số đất và dinh dưỡng cân bằng."),
                "highland_terraced_farm.csv": tr("Steep highland terraces where rainwater naturally runs downhill from upper plots to lower plots.", "Địa hình đồi núi bậc thang với độ dốc cao, nước mưa chảy tràn tự nhiên từ ô cao xuống ô thấp."),
                "greenhouse_hydro_farm.csv": tr("Enclosed smart greenhouse with high rain-roof protection and precise mist/drip irrigation.", "Nhà kính khép kín có mái che mưa toàn phần, tối ưu tưới nhỏ giọt và phun sương."),
            }
            chosen_preset = st.selectbox(tr("Built-in Farm Layouts", "Bản đồ mẫu tích hợp sẵn"), options=list(preset_maps.keys()), format_func=lambda k: preset_maps[k])
            st.markdown(f"<div style='font-size:12.5px; color:var(--text-secondary); margin-bottom:10px;'>{preset_desc[chosen_preset]}</div>", unsafe_allow_html=True)
            if st.button(tr("Load Selected Layout", "Nạp bản đồ mẫu đã chọn"), type="primary", width="stretch"):
                p_path = ROOT_DIR / "config" / "maps" / chosen_preset
                specs = load_map_from_csv(p_path)
                manager.reload_farm_map(user_id, farm_id, specs)
                _apply_mutation_result(manager, user_id, farm_id)
                st.session_state.last_action_feedback = tr(f"Loaded layout: {preset_maps[chosen_preset]}", f"Đã nạp bản đồ: {preset_maps[chosen_preset]}")
                _rerun_app()

            st.markdown(f"<div style='border-top:1px solid var(--border-subtle); margin:12px 0 8px 0; padding-top:8px; font-size:12.5px; font-weight:600; color:var(--text-secondary);'>{tr('Or Import Custom .CSV File', 'Hoặc Nạp Tệp .CSV Riêng')}</div>", unsafe_allow_html=True)
            uploaded = st.file_uploader(tr("Upload .csv map file", "Tải tệp bản đồ .csv"), type=["csv"], label_visibility="collapsed")
            if uploaded is not None:
                raw_text = uploaded.getvalue().decode("utf-8")
                parsed_specs, errors = parse_map_csv_text(raw_text)
                if errors:
                    for e in errors:
                        st.error(e)
                elif st.button(tr("Apply Uploaded CSV Map", "Áp dụng tệp CSV vừa tải lên"), width="stretch"):
                    manager.reload_farm_map(user_id, farm_id, parsed_specs)
                    _apply_mutation_result(manager, user_id, farm_id)
                    st.session_state.last_action_feedback = tr("Loaded custom CSV farm layout.", "Đã nạp bản đồ nông trại từ tệp CSV.")
                    _rerun_app()

    with col2:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('2. Easy Grid Builder', '2. Tạo Nhanh Bản đồ Lưới Mới')}</div>", unsafe_allow_html=True)
            g_col1, g_col2 = st.columns(2)
            with g_col1:
                n_rows = st.number_input(tr("Number of Rows", "Số hàng ngang"), min_value=1, max_value=6, value=2)
                base_area = st.number_input(tr("Plot Area in m²", "Diện tích mỗi ô m²"), min_value=50.0, max_value=2000.0, value=250.0, step=50.0)
            with g_col2:
                n_cols = st.number_input(tr("Number of Columns", "Số cột dọc"), min_value=1, max_value=6, value=3)
                terrain_style = st.selectbox(
                    tr("Terrain Style", "Kiểu địa hình"),
                    options=["flat", "gentle", "terraced"],
                    format_func=lambda t: {
                        "flat": tr("Flat Farmland — 0.5° slope", "Đồng bằng bằng phẳng — dốc 0.5°"),
                        "gentle": tr("Gentle Hillside — 3.5° slope", "Đồi thoai thoải — dốc 3.5°"),
                        "terraced": tr("Terraced Mountain — 9.0° slope", "Ruộng bậc thang — dốc 9.0°"),
                    }[t],
                )
            start_cond = st.selectbox(
                tr("Starting Condition", "Trạng thái khởi đầu"),
                options=["optimal", "dry", "low_n"],
                format_func=lambda c: {
                    "optimal": tr("Optimal Healthy — Balanced moisture & nutrients", "Tối ưu Khỏe mạnh — Ẩm độ & dinh dưỡng cân bằng"),
                    "dry": tr("Dry Drought Challenge — Low starting moisture ~16%", "Thử thách Khô hạn — Độ ẩm ban đầu thấp ~16%"),
                    "low_n": tr("Low Nutrient Challenge — Low nitrogen ~65 mg/kg", "Thử thách Thiếu Đạm — Hàm lượng đạm thấp ~65 mg/kg"),
                }[c],
            )
            if st.button(tr("Generate New Grid Map", "Khởi tạo Bản đồ Lưới mới"), type="primary", width="stretch"):
                slope_map = {"flat": 0.5, "gentle": 3.5, "terraced": 9.0}
                elev_step_map = {"flat": 0.2, "gentle": 1.2, "terraced": 3.0}
                new_specs = generate_custom_grid_map(
                    rows=int(n_rows),
                    cols=int(n_cols),
                    default_crop="Diverse",
                    default_soil="diverse",
                    top_elevation_m=15.0,
                    elevation_drop_per_row=elev_step_map[terrain_style],
                    area_m2=float(base_area),
                    slope_deg=slope_map[terrain_style],
                )
                for sp in new_specs:
                    sp.elevation_m = round(15.0 - sp.row * elev_step_map[terrain_style] - sp.col * 0.3, 1)
                    if start_cond == "optimal":
                        sp.initial_moisture_pct = 32.0
                        sp.initial_n_mg_kg = 108.0
                    elif start_cond == "dry":
                        sp.initial_moisture_pct = 16.0
                        sp.initial_n_mg_kg = 104.0
                    elif start_cond == "low_n":
                        sp.initial_moisture_pct = 31.0
                        sp.initial_n_mg_kg = 65.0
                manager.reload_farm_map(user_id, farm_id, new_specs)
                _apply_mutation_result(manager, user_id, farm_id)
                st.session_state.last_action_feedback = tr(f"Generated {int(n_rows)}x{int(n_cols)} grid map · {terrain_style} · {start_cond}.", f"Đã tạo bản đồ lưới {int(n_rows)}x{int(n_cols)} mới.")
                _rerun_app()

    with st.container(border=True):
        st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('3. Visual Plot Customizer & Live 2D Preview', '3. Tùy chỉnh Từng Phân khu & Xem trước Bản đồ 2D')}</div>", unsafe_allow_html=True)
        zones_flat = [z.flat_summary() for z in farm.zones.values()]
        max_r = max(z["row"] for z in zones_flat) + 1
        max_c = max(z["col"] for z in zones_flat) + 1
        z_mat = np.full((max_r, max_c), np.nan)
        text_mat = [["" for _ in range(max_c)] for _ in range(max_r)]
        for zf in zones_flat:
            r, c = zf["row"], zf["col"]
            z_mat[r, c] = float(zf["soil_moisture_pct"])
            text_mat[r][c] = f"<b>{zf['zone_id']}</b><br>{zf['crop_type']}<br>{zf['soil_type']} · {zf['soil_moisture_pct']:.0f}%"

        pv_col, ed_col = st.columns([1.15, 1.0])
        with pv_col:
            pt = get_plotly_theme()
            fig_pv = go.Figure(
                data=go.Heatmap(
                    z=z_mat,
                    text=text_mat,
                    texttemplate="%{text}",
                    textfont={"size": 12, "color": pt["heatmap_text"]},
                    colorscale=pt["pos_scale"],
                    showscale=False,
                    xgap=6,
                    ygap=6,
                    hoverinfo="text",
                )
            )
            fig_pv.update_layout(
                height=310,
                margin=dict(l=16, r=16, t=12, b=16),
                paper_bgcolor=pt["paper_bg"],
                plot_bgcolor=pt["plot_bg"],
                font=dict(color=pt["font_color"], family="Inter, sans-serif", size=12),
                xaxis=dict(tickvals=list(range(max_c)), ticktext=[f"{tr('Col', 'Cột')} {c + 1}" for c in range(max_c)], showgrid=False),
                yaxis=dict(tickvals=list(range(max_r)), ticktext=[f"{tr('Row', 'Hàng')} {r + 1}" for r in range(max_r)], autorange="reversed", showgrid=False),
            )
            st.plotly_chart(fig_pv, key="plotly_map_gen_preview", width="stretch", config={"displayModeBar": False})

        with ed_col:
            zone_ids = list(farm.zones.keys())
            sel_zid = st.selectbox(
                tr("Select Plot to Customize", "Chọn ô đất muốn chỉnh sửa"),
                options=zone_ids,
                format_func=lambda zid: f"{zid} — {farm.zones[zid].zone_name} · {farm.zones[zid].crop.crop_type}",
            )
            sel_z = farm.zones[sel_zid]
            new_zname = st.text_input(tr("Plot Name", "Tên phân khu"), value=sel_z.zone_name)
            ep1, ep2 = st.columns(2)
            crop_opts = list(CROP_PROFILES.keys())
            soil_opts = list(SOIL_HYDRAULIC_TABLE.keys())
            irr_opts = list(IRRIGATION_EFFICIENCY.keys())
            with ep1:
                new_crop = st.selectbox(tr("Crop Type", "Loại cây trồng"), options=crop_opts, index=crop_opts.index(sel_z.crop.crop_type) if sel_z.crop.crop_type in crop_opts else 0)
                new_irr = st.selectbox(tr("Irrigation Method", "Kiểu tưới"), options=irr_opts, index=irr_opts.index(sel_z.actuators.irrigation_method) if sel_z.actuators.irrigation_method in irr_opts else 0)
            with ep2:
                new_soil = st.selectbox(tr("Soil Type", "Loại đất"), options=soil_opts, index=soil_opts.index(sel_z.soil.soil_type) if sel_z.soil.soil_type in soil_opts else 0)
                new_elev = st.number_input(tr("Elevation in m", "Cao độ tính bằng m"), min_value=0.0, max_value=2500.0, value=float(sel_z.elevation_m), step=0.5)
            cond_preset = st.selectbox(
                tr("Starting Condition Preset", "Mẫu trạng thái phân khu"),
                options=["keep", "optimal", "dry", "wet", "low_n", "acidic"],
                format_func=lambda p: {
                    "keep": tr("Keep Current Readings", "Giữ nguyên thông số hiện tại"),
                    "optimal": tr("Optimal Healthy — 32% moisture · 110 N · pH 6.4", "Tối ưu Khỏe mạnh — Ẩm 32% · Đạm 110 · pH 6.4"),
                    "dry": tr("Dry Soil — 15% moisture", "Đất khô hạn — Ẩm 15%"),
                    "wet": tr("Waterlogged — 52% moisture", "Đất ngập úng — Ẩm 52%"),
                    "low_n": tr("Low Nitrogen — 62 mg/kg", "Thiếu đạm — 62 mg/kg"),
                    "acidic": tr("Acidic Soil — pH 5.0", "Đất chua — pH 5.0"),
                }[p],
            )
            if st.button(tr("Update Selected Plot", "Cập nhật Phân khu đã chọn"), type="primary", width="stretch"):
                manager.update_plot_config(
                    user_id, farm_id, sel_zid, new_zname, new_crop, new_soil, new_irr, float(new_elev), cond_preset
                )
                _apply_mutation_result(manager, user_id, farm_id)
                st.session_state.last_action_feedback = tr(f"Updated plot {sel_zid} — {new_zname}.", f"Đã cập nhật phân khu {sel_zid} — {new_zname}.")
                _rerun_app()

    with st.container(border=True):
        st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('4. Current Farm Layout Summary & Export', '4. Bảng Tóm tắt Bản đồ & Xuất tệp CSV')}</div>", unsafe_allow_html=True)
        summary_rows = ""
        for z in farm.zones.values():
            summary_rows += (
                f"<tr>"
                f"<td><strong>{z.zone_id}</strong> — {z.zone_name}</td>"
                f"<td>R{z.row + 1} · C{z.col + 1}</td>"
                f"<td>{z.crop.crop_type}</td>"
                f"<td>{z.soil.soil_type}</td>"
                f"<td>{z.area_m2:.0f} m² · {z.elevation_m:.1f} m</td>"
                f"<td>{z.actuators.irrigation_method}</td>"
                f"</tr>"
            )
        st.markdown(
            f"<div style='overflow-x:auto; margin-bottom:10px;'>"
            f"<table class='ember-table'>"
            f"<thead><tr>"
            f"<th>{tr('Plot', 'Phân khu')}</th>"
            f"<th>{tr('Grid', 'Vị trí')}</th>"
            f"<th>{tr('Crop', 'Cây trồng')}</th>"
            f"<th>{tr('Soil', 'Loại đất')}</th>"
            f"<th>{tr('Area & Elevation', 'Diện tích & Cao độ')}</th>"
            f"<th>{tr('Irrigation', 'Kiểu tưới')}</th>"
            f"</tr></thead><tbody>{summary_rows}</tbody></table></div>",
            unsafe_allow_html=True,
        )

        current_specs = farm.export_current_map_Specs()
        df_specs = pd.DataFrame([s.to_dict() for s in current_specs])
        csv_download = df_specs.to_csv(index=False)
        st.download_button(
            label=tr("Download Farm Map .CSV", "Tải bản đồ .CSV về máy"),
            data=csv_download,
            file_name="custom_farm_map.csv",
            mime="text/csv",
            width="stretch",
        )

        with st.expander(tr("Advanced: Raw CSV Table Editor", "Nâng cao: Chỉnh sửa Bảng CSV Chi tiết")):
            edited_df = st.data_editor(
                df_specs,
                width="stretch",
                num_rows="dynamic",
                column_config={
                    "crop_type": st.column_config.SelectboxColumn(tr("Crop", "Cây trồng"), options=list(CROP_PROFILES.keys()), required=True),
                    "soil_type": st.column_config.SelectboxColumn(tr("Soil", "Loại đất"), options=list(SOIL_HYDRAULIC_TABLE.keys()), required=True),
                    "irrigation_method": st.column_config.SelectboxColumn(tr("Irrigation", "Kiểu tưới"), options=list(IRRIGATION_EFFICIENCY.keys()), required=True),
                },
            )
            if st.button(tr("Apply Edited Table to Live Farm", "Áp dụng bảng đã chỉnh sửa vào Nông trại"), width="stretch"):
                csv_buf = edited_df.to_csv(index=False)
                parsed_specs, errs = parse_map_csv_text(csv_buf)
                if not errs and parsed_specs:
                    manager.reload_farm_map(user_id, farm_id, parsed_specs)
                    _apply_mutation_result(manager, user_id, farm_id)
                    _rerun_app()


def render_admin_page(manager: FarmManager) -> None:
    farm: Farm = st.session_state.farm
    perm: dict = st.session_state.active_farm_perm
    user_id: int = st.session_state.auth_user["id"]
    farm_id: str = st.session_state.active_farm_id

    if not perm["is_admin"]:
        st.error(tr("Only the Farm Admin can access Farm Admin & Database Management.", "Chỉ Farm Admin mới được truy cập trang Quản trị & CSDL."))
        return

    st.markdown(f"<div class='ember-section-title'>{tr('Farm Admin, RBAC Permissions & SQLite 30-Day Retention', 'Quản trị Nông trại, Phân quyền RBAC & Dọn dẹp CSDL 30 ngày')}</div>", unsafe_allow_html=True)

    fb = st.session_state.get("last_action_feedback", "")
    if fb:
        st.markdown(f"<div class='ember-feedback'>{fb}</div>", unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('1. Farm Identity & Shareable Farm ID', '1. Định danh Nông trại & Farm ID')}</div>", unsafe_allow_html=True)
        id_c1, id_c2 = st.columns([2.0, 3.0])
        with id_c1:
            st.code(farm_id)
        with id_c2:
            st.markdown(
                f"<div style='font-size:13px; color:var(--text-secondary); padding-top:4px;'>"
                f"{tr('Share this Farm ID with your teammates after granting their username access below. Each farm runs an isolated SQLite DB at ', 'Chia sẻ Farm ID này cho thành viên sau khi cấp quyền cho username ở bên dưới. Mỗi nông trại có file SQLite riêng tại ')}"
                f"<code>data/farms/{farm_id}.db</code>.</div>",
                unsafe_allow_html=True,
            )

    col_rbac, col_db = st.columns(2)
    with col_rbac:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('2. Member Access Control (Zone RBAC)', '2. Phân quyền Thành viên theo Phân khu')}</div>", unsafe_allow_html=True)
            members = manager.list_farm_permissions(farm_id, user_id)
            for idx, mem in enumerate(members):
                m_c1, m_c2 = st.columns([3.2, 1.0])
                zones_lbl = tr("ALL ZONES", "TOÀN BỘ") if mem["role"] == "admin" else ", ".join(mem["allowed_zones"])
                with m_c1:
                    st.markdown(
                        f"<div style='padding:6px 0; border-bottom:1px solid var(--border-subtle); font-size:13px; color:var(--text-primary);'>"
                        f"<strong>@{mem['username']}</strong> · <span class='role-badge role-{mem['role']}'>{mem['role']}</span><br>"
                        f"<span style='font-size:11.5px; color:var(--text-muted);'>{tr('Zones', 'Phân khu')}: {zones_lbl}</span>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                with m_c2:
                    if mem["role"] != "admin":
                        if st.button(tr("Revoke", "Thu hồi"), key=f"btn_revoke_{idx}_{mem['username']}", width="stretch"):
                            manager.revoke_permission(farm_id, user_id, mem["username"])
                            st.session_state.last_action_feedback = tr(f"Revoked access for @{mem['username']}.", f"Đã thu hồi quyền của @{mem['username']}.")
                            _rerun_app()

            st.markdown(f"<div style='margin-top:12px; font-weight:600; font-size:13px;'>{tr('Grant or Update Member Access', 'Cấp hoặc Cập nhật quyền Thành viên')}</div>", unsafe_allow_html=True)
            grant_uname = st.text_input(tr("Registered Username", "Username đã đăng ký"), key="adm_grant_uname")
            grant_role = st.selectbox(
                tr("Role", "Vai trò"),
                options=["operator", "viewer"],
                format_func=lambda r: tr("Operator (View + Control Assigned Zones)", "Operator (Xem & Điều khiển phân khu được giao)") if r == "operator" else tr("Viewer (Read-Only on Assigned Zones)", "Viewer (Chỉ xem phân khu được giao)"),
                key="adm_grant_role",
            )
            all_zids = list(farm.zones.keys())
            grant_zones = st.multiselect(
                tr("Allowed Zones", "Các phân khu được phép truy cập"),
                options=all_zids,
                default=[all_zids[0]] if all_zids else [],
                key="adm_grant_zones",
            )
            if st.button(tr("Save Member Permission", "Lưu Phân quyền"), key="btn_grant_perm", type="primary", width="stretch"):
                try:
                    saved = manager.grant_permission(farm_id, user_id, grant_uname, grant_role, grant_zones)
                    st.session_state.last_action_feedback = tr(
                        f"Granted @{saved['username']} ({saved['role']}) access to {', '.join(saved['allowed_zones'])}.",
                        f"Đã cấp quyền {saved['role']} cho @{saved['username']} tại {', '.join(saved['allowed_zones'])}.",
                    )
                    _rerun_app()
                except (ValueError, LookupError, PermissionError) as exc:
                    st.error(str(exc))

    with col_db:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('3. Per-Farm SQLite DB & 30-Day Retention', '3. CSDL SQLite Riêng & Chính sách Xóa log quá 30 ngày')}</div>", unsafe_allow_html=True)
            stats = manager.get_farm_db_stats(farm_id, user_id)
            counts = stats["counts"]
            st.markdown(
                f"<div class='ember-scenario-box'>"
                f"<div><strong>{tr('Database File', 'Tệp CSDL')}:</strong> <code>{stats['db_path']}</code></div>"
                f"<div><strong>{tr('Disk Size', 'Dung lượng trên đĩa')}:</strong> {stats['total_size_bytes'] / 1024:.1f} KB ({stats['total_size_bytes']:,} bytes)</div>"
                f"<div><strong>{tr('Sync Version', 'Phiên bản đồng bộ')}:</strong> v{stats['version']} · @{stats['updated_by']} ({stats['updated_at']})</div>"
                f"<div><strong>{tr('Retention Policy', 'Chính sách lưu trữ')}:</strong> {DEFAULT_RETENTION_DAYS} {tr('days UTC rolling window + SQLite VACUUM', 'ngày UTC gần nhất + nén file SQLite VACUUM')}</div>"
                f"<div><strong>{tr('Log Rows', 'Số dòng log')}:</strong> farm_telemetry={counts['farm_telemetry']}, zone_telemetry={counts['zone_telemetry']}, faas_events={counts['faas_events']}, command_logs={counts['command_logs']}</div>"
                f"<div><strong>{tr('Oldest Log (UTC)', 'Log cũ nhất (UTC)')}:</strong> {stats['oldest_created_at'] or '-'}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
            ret_res = st.session_state.pop("last_retention_result", None)
            if ret_res:
                st.info(
                    tr(
                        f"Cleanup Complete (cutoff < {ret_res['cutoff_utc']}): deleted {ret_res['total_deleted']} expired rows "
                        f"(farm={ret_res['deleted_farm_telemetry']}, zone={ret_res['deleted_zone_telemetry']}, faas={ret_res['deleted_faas_events']}, cmd={ret_res['deleted_command_logs']}). "
                        f"Size: {ret_res['size_before_bytes'] / 1024:.1f} KB -> {ret_res['size_after_bytes'] / 1024:.1f} KB.",
                        f"Đã dọn xong (cũ hơn {ret_res['cutoff_utc']}): xóa {ret_res['total_deleted']} dòng quá hạn "
                        f"(farm={ret_res['deleted_farm_telemetry']}, zone={ret_res['deleted_zone_telemetry']}, faas={ret_res['deleted_faas_events']}, cmd={ret_res['deleted_command_logs']}). "
                        f"Dung lượng: {ret_res['size_before_bytes'] / 1024:.1f} KB -> {ret_res['size_after_bytes'] / 1024:.1f} KB.",
                    )
                )

            db_b1, db_b2 = st.columns(2)
            with db_b1:
                if st.button(tr("Run 30-Day Cleanup & VACUUM", "Dọn log quá 30 ngày & Nén DB"), key="btn_run_retention", type="primary", width="stretch"):
                    res = manager.run_retention_cleanup(farm_id, user_id, retention_days=DEFAULT_RETENTION_DAYS, compact=True)
                    st.session_state.last_retention_result = res
                    _rerun_app()
            with db_b2:
                if st.button(tr("Demo: Seed 50 Expired Logs (>35d)", "Demo: Tạo 50 log giả >35 ngày"), key="btn_seed_expired", width="stretch"):
                    seeded = manager.seed_demo_expired_logs(farm_id, user_id, days_old=35, count=50)
                    st.session_state.last_action_feedback = tr(
                        f"Inserted {seeded['total_inserted']} demo expired rows dated {seeded['created_at']}. Click 'Run 30-Day Cleanup & VACUUM' to see them deleted & DB shrunk!",
                        f"Đã thêm {seeded['total_inserted']} dòng log quá hạn ngày {seeded['created_at']}. Bấm 'Dọn log quá 30 ngày & Nén DB' để xem xóa & giảm dung lượng!",
                    )
                    _rerun_app()

    with st.container(border=True):
        st.markdown(f"<div class='ember-section-title' style='margin-top:0; color:var(--accent-rose);'>{tr('4. Danger Zone — Permanently Delete Farm (Admin-Only)', '4. Vùng Nguy hiểm — Xóa Vĩnh viễn Nông trại (Chỉ Admin)')}</div>", unsafe_allow_html=True)
        confirm_id = st.text_input(
            tr(f"Type '{farm_id}' to confirm permanent deletion of this farm and its SQLite DB", f"Nhập chính xác '{farm_id}' để xác nhận xóa vĩnh viễn nông trại & file SQLite"),
            key="adm_delete_confirm",
        )
        if st.button(tr("Delete Farm Permanently", "Xóa Vĩnh viễn Nông trại"), key="btn_delete_farm", width="stretch"):
            if confirm_id.strip().upper() != farm_id:
                st.error(tr(f"Confirmation does not match '{farm_id}'.", f"Mã xác nhận không khớp '{farm_id}'."))
            else:
                manager.delete_farm(farm_id, user_id)
                _clear_farm_session()
                st.session_state.last_action_feedback = tr(f"Deleted farm '{farm_id}' and its SQLite database.", f"Đã xóa vĩnh viễn nông trại '{farm_id}' cùng tệp CSDL.")
                _rerun_app()


def render_sidebar(manager: FarmManager) -> str:
    farm: Farm = st.session_state.farm
    user: dict = st.session_state.auth_user
    perm: dict = st.session_state.active_farm_perm
    visible_zones: List[str] = st.session_state.visible_zones
    user_id: int = user["id"]
    farm_id: str = st.session_state.active_farm_id
    is_admin: bool = perm["is_admin"]
    role: str = perm["role"]

    with st.sidebar:
        st.markdown(
            f"<div style='display:flex; align-items:center; gap:10px; padding:4px 0 10px 0; border-bottom:1px solid var(--border-subtle); margin-bottom:10px;'>"
            f"{BRAND_SVG}<span style='font-size:17px; font-weight:700; color:var(--text-primary);'>Virtual Farm Lab</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        zones_summary = tr("All Zones", "Toàn bộ") if is_admin else (", ".join(visible_zones) if visible_zones else "-")
        st.markdown(
            f"<div class='ember-scenario-box' style='margin-top:0; margin-bottom:10px;'>"
            f"<div><strong>@{user['username']}</strong> · <span class='role-badge role-{role}'>{role}</span></div>"
            f"<div>{tr('Farm ID', 'Mã')}: <span class='farm-id-pill'>{farm_id}</span></div>"
            f"<div style='margin-bottom:0;'>{tr('Scope', 'Phạm vi')}: {zones_summary}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        sb_c1, sb_c2 = st.columns(2)
        with sb_c1:
            if st.button(tr("Switch Farm", "Đổi nông trại"), key="btn_sb_switch_farm", width="stretch"):
                _clear_farm_session()
                _rerun_app()
        with sb_c2:
            if st.button(tr("Sign Out", "Đăng xuất"), key="btn_sb_logout", width="stretch"):
                _logout()
                _rerun_app()

        st.markdown(f"<div style='font-size:11.5px; font-weight:600; color:var(--text-muted); text-transform:uppercase; letter-spacing:0.5px; margin:10px 0 6px 0;'>{tr('Navigation', 'Điều hướng')}</div>", unsafe_allow_html=True)
        nav_items = {
            "overview": tr("1. Overview", "1. Tổng quan"),
            "controls": tr("2. Farm Controls", "2. Điều khiển nông trại"),
            "charts": tr("3. Charts & Trends", "3. Biểu đồ phân tích"),
            "sensors": tr("4. Sensor Settings", "4. Cài đặt cảm biến"),
        }
        if is_admin:
            nav_items["map_gen"] = tr("5. Map Generator", "5. Tạo bản đồ")
            nav_items["admin"] = tr("6. Farm Admin & DB", "6. Quản trị & CSDL")

        selected_page = st.radio(
            label="Navigation",
            options=list(nav_items.keys()),
            format_func=lambda k: nav_items[k],
            label_visibility="collapsed",
        )

        st.markdown(f"<div style='border-top:1px solid var(--border-subtle); margin:14px 0 10px 0; padding-top:12px; font-size:11.5px; font-weight:600; color:var(--text-muted); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Weather Environment', 'Kịch bản Thời tiết')}</div>", unsafe_allow_html=True)

        scen_keys = list(SCENARIO_CATALOG.keys())
        lang = st.session_state.get("lang", "en")
        scen_labels = {k: SCENARIO_CATALOG[k][lang]["title"] for k in scen_keys}
        cur_idx = scen_keys.index(farm.scenario.id) if farm.scenario.id in scen_keys else 0
        chosen_scen = st.selectbox(
            tr("Select Regional Weather", "Chọn vùng khí hậu"),
            options=scen_keys,
            index=cur_idx,
            format_func=lambda k: scen_labels[k],
            disabled=not is_admin,
            help=tr("Admin-only: Switch the active weather pattern.", "Chỉ Admin: Chuyển đổi kiểu thời tiết toàn nông trại."),
        )
        if is_admin and chosen_scen != farm.scenario.id:
            manager.execute_action(user_id, farm_id, "set_scenario", {"scenario_id": chosen_scen}, "ALL")
            _apply_mutation_result(manager, user_id, farm_id)
            st.session_state.last_action_feedback = ""
            _rerun_app()

        s_info = SCENARIO_CATALOG[chosen_scen][lang]
        st.markdown(
            f"<div class='ember-scenario-box'>"
            f"<div><strong>{tr('Region', 'Vùng đặc trưng')}:</strong> {s_info['region']}</div>"
            f"<div><strong>{tr('Characteristics', 'Đặc điểm')}:</strong> {s_info['climate']}</div>"
            f"<div><strong>{tr('Farm Impact', 'Tác động')}:</strong> {s_info['impact']}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )

        if is_admin:
            st.markdown(f"<div style='border-top:1px solid var(--border-subtle); margin:12px 0 10px 0; padding-top:12px; font-size:11.5px; font-weight:600; color:var(--text-muted); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Simulation Stepping', 'Tiến trình Mô phỏng')}</div>", unsafe_allow_html=True)

            s_col1, s_col2 = st.columns(2)
            step_buttons = [
                (s_col1, tr("+10 Min", "+10 Phút"), "btn_step_10m", 1, 10, tr("Advance simulation by 10 minutes.", "Tiến thời gian mô phỏng thêm 10 phút.")),
                (s_col2, tr("+1 Hour", "+1 Giờ"), "btn_step_1h", 6, 10, tr("Advance simulation by 1 hour.", "Tiến thời gian mô phỏng thêm 1 giờ.")),
                (s_col1, tr("+6 Hours", "+6 Giờ"), "btn_step_6h", 36, 10, tr("Fast-forward 6 hours.", "Tua nhanh 6 giờ liên tiếp.")),
                (s_col2, tr("+1 Day", "+1 Ngày"), "btn_step_1d", 144, 10, tr("Simulate a full 24-hour cycle.", "Mô phỏng trọn vẹn 1 ngày đêm 24 giờ.")),
                (s_col1, tr("+1 Week", "+1 Tuần"), "btn_step_1w", 168, 60, tr("Fast-forward 1 week (7 days).", "Tua nhanh 1 tuần (7 ngày).")),
                (s_col2, tr("+1 Month", "+1 Tháng"), "btn_step_1mo", 720, 60, tr("Fast-forward 1 month (30 days).", "Tua nhanh 1 tháng (30 ngày).")),
            ]
            for col_obj, lbl, btn_key, n_steps, dt_min, help_txt in step_buttons:
                with col_obj:
                    if st.button(lbl, key=btn_key, width="stretch", help=help_txt):
                        manager.step_farm(user_id, farm_id, steps=n_steps, dt_minutes=dt_min)
                        _apply_mutation_result(manager, user_id, farm_id)
                        _rerun_app()

            auto_val = st.toggle(
                tr("Auto-Run Simulation", "Tự động chạy liên tục"),
                value=st.session_state.auto_run,
                help=tr("Continuously advances simulation time and persists to SQLite.", "Tự động chạy mô phỏng liên tục & lưu vào SQLite."),
            )
            st.session_state.auto_run = auto_val
            if auto_val:
                st.markdown(f"<div style='padding:2px 0 8px 2px;'><span class='running-shimmer'>{tr('Running', 'Đang chạy')}</span></div>", unsafe_allow_html=True)

            st.markdown(f"<div style='border-top:1px solid var(--border-subtle); margin:10px 0 8px 0; padding-top:10px; font-size:11.5px; font-weight:600; color:var(--text-muted); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Quick Actions', 'Thao tác Nhanh')}</div>", unsafe_allow_html=True)
            q_col1, q_col2 = st.columns(2)
            with q_col1:
                if st.button(tr("Water All", "Tưới toàn bộ"), width="stretch", help=tr("Apply drip irrigation scaled to every plot immediately.", "Tưới nhỏ giọt ngay theo diện tích cho từng phân khu.")):
                    res = manager.execute_scaled_watering(user_id, farm_id, "ALL", 9.0, "drip", clear_dry_threshold=True)
                    _apply_mutation_result(manager, user_id, farm_id)
                    st.session_state.last_action_feedback = tr(f"Applied {res['total_liters']:.0f} L drip irrigation across all plots.", f"Đã tưới nhỏ giọt {res['total_liters']:.0f} Lít cho toàn bộ phân khu.")
                    _rerun_app()
                if st.button(tr("Shade 60%", "Che nắng 60%"), width="stretch", help=tr("Deploy overhead shade nets to 60% across all plots to cool leaves.", "Kéo lưới che nắng mức 60% cho toàn bộ phân khu để hạ nhiệt lá.")):
                    manager.execute_action(user_id, farm_id, "set_shade", {"shade_pct": 60.0}, "ALL")
                    _apply_mutation_result(manager, user_id, farm_id)
                    st.session_state.last_action_feedback = tr("Deployed 60% shade net across all plots.", "Đã kéo lưới che nắng 60% cho toàn bộ phân khu.")
                    _rerun_app()
            with q_col2:
                if st.button(tr("Feed NPK", "Bón phân NPK"), width="stretch", help=tr("Apply balanced 20-20-20 NPK nutrients to all plots.", "Bón phân NPK cân bằng 20-20-20 cho toàn nông trại.")):
                    manager.execute_action(user_id, farm_id, "fertilize", {"preset": "balanced_npk_20_20_20"}, "ALL")
                    _apply_mutation_result(manager, user_id, farm_id)
                    st.session_state.last_action_feedback = tr("Applied Balanced NPK 20-20-20 to all plots.", "Đã bón phân NPK cân bằng 20-20-20 cho toàn nông trại.")
                    _rerun_app()
                if st.button(tr("Reset Farm", "Đặt lại"), width="stretch", help=tr("Reset this farm's simulation & logs back to baseline.", "Khôi phục nông trại này về trạng thái khởi đầu tiêu chuẩn.")):
                    manager.reset_farm(user_id, farm_id, start_time=get_client_local_now())
                    _apply_mutation_result(manager, user_id, farm_id)
                    st.session_state.last_action_feedback = tr("Reset farm simulation to baseline.", "Đã đặt lại nông trại về trạng thái ban đầu.")
                    _rerun_app()
        else:
            st.info(tr(
                f"Synced Member Mode ({role.upper()}): Farm-wide simulation clock, weather scenarios, Map Generator, and Delete Farm are restricted to the Farm Admin.",
                f"Chế độ Thành viên ({role.upper()}): Thời gian mô phỏng chung, kịch bản thời tiết, tạo bản đồ và xóa nông trại chỉ dành cho Admin.",
            ))

    return selected_page


def render_workspace_body(active_page: str, manager: FarmManager) -> None:
    render_top_header_and_guide(active_page, manager)
    if active_page == "overview":
        render_overview_page(manager)
    elif active_page == "controls":
        render_controls_page(manager)
    elif active_page == "charts":
        render_charts_page(manager)
    elif active_page == "sensors":
        render_sensor_settings_page(manager)
    elif active_page == "map_gen":
        render_map_generator_page(manager)
    elif active_page == "admin":
        render_admin_page(manager)


def _sync_session_from_db(manager: FarmManager) -> None:
    user = st.session_state.get("auth_user")
    farm_id = st.session_state.get("active_farm_id")
    perm = st.session_state.get("active_farm_perm")
    if not user or not farm_id or not perm:
        return
    try:
        sync = manager.check_sync_status(
            user_id=user["id"],
            farm_id=farm_id,
            client_version=st.session_state.get("loaded_farm_version", 0),
            client_role=perm["role"],
            client_allowed_zones=perm["allowed_zones"],
        )
    except (LookupError, PermissionError, ValueError) as exc:
        _clear_farm_session()
        st.session_state.lobby_notice = str(exc)
        _rerun_app()
        return

    if sync["perm_changed"]:
        _load_active_farm_into_session(manager, user["id"], farm_id)
        _rerun_app()
    elif sync["needs_reload"]:
        _load_active_farm_into_session(manager, user["id"], farm_id)


@st.fragment(run_every="1.4s")
def render_auto_running_workspace(active_page: str, manager: FarmManager) -> None:
    user = st.session_state.get("auth_user")
    farm_id = st.session_state.get("active_farm_id")
    perm = st.session_state.get("active_farm_perm", {})
    if perm.get("is_admin") and st.session_state.get("auto_run", False) and user and farm_id:
        manager.step_farm(user["id"], farm_id, steps=1, dt_minutes=10, is_autorun=True)
        _load_active_farm_into_session(manager, user["id"], farm_id)
    render_workspace_body(active_page, manager)


@st.fragment(run_every="2s")
def render_synced_workspace(active_page: str, manager: FarmManager) -> None:
    _sync_session_from_db(manager)
    render_workspace_body(active_page, manager)


def main() -> None:
    st.set_page_config(
        page_title="Virtual Farm Lab",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    init_session_state()
    st.markdown(build_theme_css(st.session_state.theme_mode), unsafe_allow_html=True)
    manager = get_active_manager()

    if not st.session_state.get("auth_user"):
        render_auth_screen(manager)
        return

    if not st.session_state.get("active_farm_id"):
        render_farm_lobby(manager)
        return

    if "farm" not in st.session_state or st.session_state.farm is None:
        try:
            _load_active_farm_into_session(
                manager,
                st.session_state.auth_user["id"],
                st.session_state.active_farm_id,
            )
        except (LookupError, PermissionError, ValueError) as exc:
            _clear_farm_session()
            st.session_state.lobby_notice = str(exc)
            render_farm_lobby(manager)
            return

    active_page = render_sidebar(manager)
    perm = st.session_state.get("active_farm_perm", {})
    if perm.get("is_admin") and st.session_state.get("auto_run", False):
        render_auto_running_workspace(active_page, manager)
    else:
        render_synced_workspace(active_page, manager)


if __name__ == "__main__":
    main()
