/** @odoo-module **/

import { Component, onMounted, onPatched, onWillStart, onWillUnmount, proxy, signal, t, useProps } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { cookie } from "@web/core/browser/cookie";
import { getCustomColor } from "@web/core/colors/colors";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

function getChartThemePalette() {
    const scheme = cookie.get("color_scheme");
    return {
        textColor: getCustomColor(scheme, "#0f172a", "#e4e4e5"),
        mutedColor: getCustomColor(scheme, "#64748b", "#a1a1aa"),
        gridColor: getCustomColor(scheme, "#e2e8f0", "rgba(255, 255, 255, 0.12)"),
        surfaceBorder: getCustomColor(scheme, "#ffffff", "#26262b"),
    };
}

function buildCenterTextPlugin(centerValue, centerLabel, palette) {
    return {
        id: "automobileCenterLabel",
        afterDraw(chart) {
            if (!centerValue) {
                return;
            }
            const meta = chart.getDatasetMeta(0);
            if (!meta || !meta.data || !meta.data.length) {
                return;
            }
            const { ctx } = chart;
            const { x, y } = meta.data[0];
            ctx.save();
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillStyle = palette.textColor;
            ctx.font = "700 20px Inter, system-ui, -apple-system, sans-serif";
            ctx.fillText(String(centerValue), x, centerLabel ? y - 8 : y);
            if (centerLabel) {
                ctx.fillStyle = palette.mutedColor;
                ctx.font = "500 11px Inter, system-ui, -apple-system, sans-serif";
                ctx.fillText(String(centerLabel), x, y + 12);
            }
            ctx.restore();
        },
    };
}

export class DashboardKpiCard extends Component {
    static template = "automobile_sales.DashboardKpiCard";
    props = useProps({
        kpi: t.object(),
        onDrillDown: t.function(),
    });

    onClick() {
        if (this.props.kpi.action) {
            this.props.onDrillDown(this.props.kpi.action);
        }
    }
}

export class DashboardChartCard extends Component {
    static template = "automobile_sales.DashboardChartCard";
    props = useProps({
        title: t.string(),
        chartType: t.string(), // 'grouped_bar' | 'hbar' | 'doughnut'
        payload: t.or([t.object(), t.boolean()]).optional(),
        onDrillDown: t.function(),
        extraClass: t.string().optional(),
    });

    canvasRef = signal.ref();

    setup() {
        this.chart = null;
        onWillStart(() => loadBundle("web.chartjs_lib"));
        onMounted(() => this.renderChart());
        onPatched(() => this.renderChart());
        onWillUnmount(() => this.destroyChart());
    }

    get hasData() {
        const p = this.props.payload;
        if (!p) {
            return false;
        }
        if (this.props.chartType === "grouped_bar") {
            return (p.datasets || []).some((ds) => (ds.data || []).some((v) => v > 0));
        }
        if (this.props.chartType === "doughnut") {
            return (p.items || []).some((it) => it.count > 0);
        }
        return (p.data || []).some((v) => v > 0);
    }

    destroyChart() {
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }
    }

    renderChart() {
        this.destroyChart();
        const canvas = this.canvasRef();
        const ChartCtor = window.Chart;
        if (!canvas || !ChartCtor || !this.hasData) {
            return;
        }
        const config = this.buildConfig();
        if (config) {
            this.chart = new ChartCtor(canvas, config);
        }
    }

    buildConfig() {
        const p = this.props.payload;
        const onDrillDown = this.props.onDrillDown;
        const palette = getChartThemePalette();

        if (this.props.chartType === "grouped_bar") {
            return {
                type: "bar",
                data: {
                    labels: p.labels,
                    datasets: p.datasets.map((ds) => ({
                        label: ds.label,
                        data: ds.data,
                        backgroundColor: ds.color,
                        borderRadius: 4,
                        maxBarThickness: 26,
                    })),
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: {
                            position: "bottom",
                            labels: {
                                boxWidth: 10,
                                boxHeight: 10,
                                usePointStyle: true,
                                color: palette.textColor,
                                font: { size: 11 },
                            },
                        },
                        tooltip: { enabled: true },
                    },
                    scales: {
                        x: { grid: { display: false }, ticks: { color: palette.mutedColor, font: { size: 11 } } },
                        y: {
                            beginAtZero: true,
                            ticks: { precision: 0, color: palette.mutedColor, font: { size: 11 } },
                            grid: { color: palette.gridColor },
                        },
                    },
                    onClick: (_evt, elements) => {
                        if (!elements || !elements.length) {
                            return;
                        }
                        const el = elements[0];
                        const ds = p.datasets[el.datasetIndex];
                        const act = ds && ds.actions && ds.actions[el.index];
                        if (act) {
                            onDrillDown(act);
                        }
                    },
                },
            };
        }

        if (this.props.chartType === "hbar") {
            return {
                type: "bar",
                data: {
                    labels: p.labels,
                    datasets: [
                        {
                            data: p.data,
                            backgroundColor: p.color || "#2563eb",
                            borderRadius: 4,
                            barThickness: 16,
                        },
                    ],
                },
                options: {
                    indexAxis: "y",
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { display: false },
                        tooltip: { enabled: true },
                    },
                    scales: {
                        x: {
                            beginAtZero: true,
                            ticks: { precision: 0, color: palette.mutedColor, font: { size: 11 } },
                            grid: { color: palette.gridColor },
                        },
                        y: {
                            grid: { display: false },
                            ticks: { color: palette.textColor, font: { size: 11 } },
                        },
                    },
                    onClick: (_evt, elements) => {
                        if (!elements || !elements.length) {
                            return;
                        }
                        const idx = elements[0].index;
                        const act = p.actions && p.actions[idx];
                        if (act) {
                            onDrillDown(act);
                        }
                    },
                },
            };
        }

        if (this.props.chartType === "doughnut") {
            const items = p.items || [];
            return {
                type: "doughnut",
                data: {
                    labels: items.map((i) => i.label),
                    datasets: [
                        {
                            data: items.map((i) => i.count),
                            backgroundColor: items.map((i) => i.color),
                            borderWidth: 2,
                            borderColor: palette.surfaceBorder,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    cutout: "66%",
                    plugins: {
                        legend: { display: false },
                        tooltip: { enabled: true },
                    },
                    onClick: (_evt, elements) => {
                        if (!elements || !elements.length) {
                            return;
                        }
                        const idx = elements[0].index;
                        const item = items[idx];
                        if (item && item.action) {
                            onDrillDown(item.action);
                        }
                    },
                },
                plugins: [buildCenterTextPlugin(p.center_value, p.center_label, palette)],
            };
        }
        return null;
    }

    onLegendClick(item) {
        if (item && item.action) {
            this.props.onDrillDown(item.action);
        }
    }
}

export class AutomobileDashboard extends Component {
    static template = "automobile_sales.AutomobileDashboard";
    static components = { DashboardKpiCard, DashboardChartCard };
    props = useProps({ ...standardActionServiceProps });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.periodOptions = [
            { value: "this_month", label: _t("This month") },
            { value: "last_month", label: _t("Last month") },
            { value: "this_quarter", label: _t("This quarter") },
            { value: "this_year", label: _t("This year") },
            { value: "all", label: _t("All time") },
        ];
        this.serviceJobTypeOptions = [
            { value: "", label: _t("All") },
            { value: "customisation", label: _t("Vehicle Customisation") },
            { value: "pdi", label: _t("Failed PDI Repair") },
            { value: "hsrp", label: _t("HSRP Plate Fitment") },
            { value: "general", label: _t("General Service") },
        ];
        this.state = proxy({
            loading: true,
            filters: {
                period: "this_month",
                salesperson_id: "",
                category_id: "",
                vehicle_model_id: "",
                vehicle_variant_id: "",
                service_employee_id: "",
                service_job_type: "",
            },
            data: {
                role: { readiness_columns: {} },
                filter_options: {
                    salespersons: [],
                    categories: [],
                    fleet_models: [],
                    vehicle_variants: [],
                    service_employees: [],
                },
                kpis: [],
                charts: {},
                delivery_readiness: [],
                service_repairs: [],
                action_queue: [],
            },
        });
        onWillStart(() => this.loadData());
    }

    get readinessCols() {
        return (this.state.data.role && this.state.data.role.readiness_columns) || {};
    }

    get dashboardTitle() {
        const role = this.state.data.role || {};
        if (role.service_only) {
            return role.service_emp_restricted
                ? _t("My Service Dashboard")
                : _t("Service Workshop Dashboard");
        }
        return _t("Dealership Overview");
    }

    async loadData() {
        this.state.loading = true;
        try {
            const payload = await this.orm.call("automobile.dashboard", "get_dashboard_data", [
                { ...this.state.filters },
            ]);
            this.state.data = payload;
        } finally {
            this.state.loading = false;
        }
    }

    async onFilterChange(field, ev) {
        this.state.filters[field] = ev.target.value;
        if (field === "category_id") {
            this.state.filters.vehicle_model_id = "";
            this.state.filters.vehicle_variant_id = "";
        } else if (field === "vehicle_model_id") {
            this.state.filters.vehicle_variant_id = "";
        }
        await this.loadData();
    }

    isFilterSelected(field, value) {
        return String(this.state.filters[field]) === String(value);
    }

    openAction(act) {
        if (!act || !act.res_model) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            name: act.name || _t("Records"),
            res_model: act.res_model,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: act.domain || [],
            target: "current",
        });
    }

    openOrderForm(orderId) {
        if (!orderId) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "sale.order",
            res_id: orderId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openRepairForm(repairId) {
        if (!repairId) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "repair.order",
            res_id: repairId,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("actions").add("automobile_sales.dashboard", AutomobileDashboard);
