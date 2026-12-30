/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, proxy, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

export class HierarchyNodeCard extends Component {
    static template = "automobile_service.HierarchyNodeCard";
    static components = { HierarchyNodeCard };
    props = useProps({
        node: t.object(),
        selectedId: t.or([t.string(), t.boolean()]).optional(),
        isExpanded: t.boolean().optional(),
        onSelect: t.function(),
        onOpenRecord: t.function(),
        onToggleExpand: t.function().optional(),
        depth: t.number().optional(),
    });

    get isSelected() {
        return this.props.selectedId === this.props.node.id;
    }

    get hasChildren() {
        return Boolean(this.props.node.children && this.props.node.children.length);
    }

    get isExpanded() {
        return Boolean(this.props.isExpanded);
    }

    get childCountLabel() {
        const count = (this.props.node.children && this.props.node.children.length) || 0;
        return `${count} ${count === 1 ? "item" : "items"}`;
    }

    get toneClass() {
        const tone = this.props.node.status_tone || "secondary";
        return `o_vh_pill_${tone}`;
    }

    onCardClick() {
        this.props.onSelect(this.props.node);
    }

    onCardDblClick() {
        this.props.onOpenRecord(this.props.node);
    }

    onOpenBtnClick(ev) {
        ev.stopPropagation();
        this.props.onOpenRecord(this.props.node);
    }

    onToggleClick(ev) {
        ev.stopPropagation();
        if (this.props.onToggleExpand) {
            this.props.onToggleExpand(this.props.node);
        }
    }
}

export class VehicleHierarchyAction extends Component {
    static template = "automobile_service.VehicleHierarchyAction";
    static components = { HierarchyNodeCard };
    props = useProps({ ...standardActionServiceProps });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");

        this.state = proxy({
            loading: false,
            // Customer filter
            customerQuery: "",
            selectedCustomer: null,
            customerOptions: [],
            showCustomerMenu: false,
            // Vehicle filter
            vehicleQuery: "",
            selectedVehicle: null,
            vehicleOptions: [],
            showVehicleMenu: false,
            // Tree data
            customerNode: null,
            filterVehicles: [],
            trees: [],
            // UI state
            selectedNode: null,
            expandedPath: {},
            collapsedTrees: {},
            zoom: 1,
        });

        this._customerTimer = null;
        this._vehicleTimer = null;

        this._onDocClick = (ev) => {
            if (!ev.target.closest(".o_vh_filter_customer")) {
                this.state.showCustomerMenu = false;
            }
            if (!ev.target.closest(".o_vh_filter_vehicle")) {
                this.state.showVehicleMenu = false;
            }
        };

        onWillStart(async () => {
            let saved = null;
            try {
                const raw = sessionStorage.getItem("automobile_vh_return_state");
                if (raw) {
                    sessionStorage.removeItem("automobile_vh_return_state");
                    saved = JSON.parse(raw);
                }
            } catch {
                saved = null;
            }
            if (saved && (saved.selectedCustomer || saved.selectedVehicle)) {
                this.state.selectedCustomer = saved.selectedCustomer || null;
                this.state.customerQuery = saved.customerQuery || "";
                this.state.selectedVehicle = saved.selectedVehicle || null;
                this.state.vehicleQuery = saved.vehicleQuery || "";
                await Promise.all([
                    this.loadCustomerOptions(this.state.customerQuery),
                    this.loadVehicleOptions(this.state.vehicleQuery),
                    this.loadHierarchy(),
                ]);
                this.state.expandedPath = saved.expandedPath || {};
                this.state.collapsedTrees = saved.collapsedTrees || {};
                this.state.zoom = saved.zoom || 1;
                if (saved.selectedNodeId) {
                    this.state.selectedNode = this._findNodeById(saved.selectedNodeId);
                }
            } else {
                await Promise.all([this.loadCustomerOptions(""), this.loadVehicleOptions("")]);
            }
        });

        onMounted(() => {
            document.addEventListener("click", this._onDocClick);
        });

        onWillUnmount(() => {
            document.removeEventListener("click", this._onDocClick);
            clearTimeout(this._customerTimer);
            clearTimeout(this._vehicleTimer);
        });
    }

    async loadCustomerOptions(query) {
        try {
            const rows = await this.orm.call(
                "automobile.vehicle.hierarchy",
                "search_customers",
                [query || "", 20]
            );
            this.state.customerOptions = rows || [];
        } catch (err) {
            const msg = (err.data && err.data.message) || err.message || _t("Failed to search customers.");
            this.notification.add(msg, { type: "danger" });
        }
    }

    async loadVehicleOptions(query) {
        try {
            const partnerId = this.state.selectedCustomer ? this.state.selectedCustomer.id : false;
            const rows = await this.orm.call(
                "automobile.vehicle.hierarchy",
                "search_vehicles",
                [query || "", partnerId, 25]
            );
            this.state.vehicleOptions = rows || [];
        } catch (err) {
            const msg = (err.data && err.data.message) || err.message || _t("Failed to search vehicles.");
            this.notification.add(msg, { type: "danger" });
        }
    }

    async loadHierarchy() {
        const partnerId = this.state.selectedCustomer ? this.state.selectedCustomer.id : false;
        const vehicleId = this.state.selectedVehicle ? this.state.selectedVehicle.id : false;
        if (!partnerId && !vehicleId) {
            this.state.customerNode = null;
            this.state.filterVehicles = [];
            this.state.trees = [];
            this.state.selectedNode = null;
            return;
        }
        this.state.loading = true;
        try {
            const data = await this.orm.call(
                "automobile.vehicle.hierarchy",
                "get_hierarchy_data",
                [partnerId, vehicleId]
            );
            this.state.customerNode = data.customer_node || null;
            this.state.filterVehicles = data.filter_vehicles || [];
            this.state.trees = data.trees || [];
            this.state.selectedNode = null;
            this.state.expandedPath = {};
            this.state.collapsedTrees = {};
        } catch (err) {
            const msg = (err.data && err.data.message) || err.message || _t("Failed to load vehicle hierarchy.");
            this.notification.add(msg, { type: "danger" });
        } finally {
            this.state.loading = false;
        }
    }

    // --- Customer Filter Events ---
    onCustomerFocus() {
        this.state.showCustomerMenu = true;
        this.loadCustomerOptions(this.state.customerQuery);
    }

    onCustomerInput(ev) {
        const val = ev.target.value;
        this.state.customerQuery = val;
        this.state.showCustomerMenu = true;
        clearTimeout(this._customerTimer);
        this._customerTimer = setTimeout(() => this.loadCustomerOptions(val), 200);
    }

    async selectCustomer(cust) {
        this.state.selectedCustomer = cust;
        this.state.customerQuery = cust.name;
        this.state.showCustomerMenu = false;
        // Reset vehicle filter so customer's all vehicles are shown by default
        this.state.selectedVehicle = null;
        this.state.vehicleQuery = "";
        await Promise.all([this.loadVehicleOptions(""), this.loadHierarchy()]);
    }

    async clearCustomer() {
        this.state.selectedCustomer = null;
        this.state.customerQuery = "";
        this.state.showCustomerMenu = false;
        await Promise.all([this.loadVehicleOptions(this.state.vehicleQuery), this.loadHierarchy()]);
    }

    // --- Vehicle Filter Events ---
    onVehicleFocus() {
        this.state.showVehicleMenu = true;
        this.loadVehicleOptions(this.state.vehicleQuery);
    }

    onVehicleInput(ev) {
        const val = ev.target.value;
        this.state.vehicleQuery = val;
        this.state.showVehicleMenu = true;
        clearTimeout(this._vehicleTimer);
        this._vehicleTimer = setTimeout(() => this.loadVehicleOptions(val), 200);
    }

    async selectVehicle(veh) {
        this.state.selectedVehicle = veh;
        this.state.vehicleQuery = veh ? veh.name : "";
        this.state.showVehicleMenu = false;
        await this.loadHierarchy();
    }

    async clearVehicle() {
        this.state.selectedVehicle = null;
        this.state.vehicleQuery = "";
        this.state.showVehicleMenu = false;
        await this.loadHierarchy();
    }

    async onSelectFleetPill(veh) {
        if (!veh) {
            await this.clearVehicle();
        } else {
            await this.selectVehicle(veh);
        }
    }

    // --- Tree & Node Actions ---
    onSelectNode(node) {
        this.state.selectedNode = node;
    }

    closeDrawer() {
        this.state.selectedNode = null;
    }

    _saveReturnState() {
        try {
            sessionStorage.setItem(
                "automobile_vh_return_state",
                JSON.stringify({
                    selectedCustomer: this.state.selectedCustomer,
                    customerQuery: this.state.customerQuery,
                    selectedVehicle: this.state.selectedVehicle,
                    vehicleQuery: this.state.vehicleQuery,
                    expandedPath: this.state.expandedPath,
                    collapsedTrees: this.state.collapsedTrees,
                    zoom: this.state.zoom,
                    selectedNodeId: this.state.selectedNode ? this.state.selectedNode.id : null,
                })
            );
        } catch {
            // Ignore storage errors
        }
    }

    _findNodeById(nodeId) {
        if (!nodeId) {
            return null;
        }
        if (this.state.customerNode && this.state.customerNode.id === nodeId) {
            return this.state.customerNode;
        }
        const searchList = (nodes) => {
            for (const n of nodes || []) {
                if (n.id === nodeId) {
                    return n;
                }
                if (n.children && n.children.length) {
                    const found = searchList(n.children);
                    if (found) {
                        return found;
                    }
                }
            }
            return null;
        };
        for (const tree of this.state.trees) {
            if (tree.vehicle_node && tree.vehicle_node.id === nodeId) {
                return tree.vehicle_node;
            }
            for (const branch of tree.branches || []) {
                const found = searchList(branch.nodes);
                if (found) {
                    return found;
                }
            }
        }
        return null;
    }

    openRecord(node) {
        if (!node) {
            return;
        }
        if (node.download_url) {
            window.open(node.download_url, "_blank", "noopener");
            return;
        }
        if (!node.res_model || !node.res_id) {
            return;
        }
        this._saveReturnState();
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: node.res_model,
            res_id: node.res_id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openPersonRecord(emp) {
        if (!emp) {
            return;
        }
        if (emp.employee_id) {
            this.openRecord({ res_model: "hr.employee", res_id: emp.employee_id });
        } else if (emp.user_id) {
            this.openRecord({ res_model: "res.users", res_id: emp.user_id });
        }
    }

    getBranchNodes(tree) {
        return (tree.branches || []).map((branch) => ({
            id: `v${tree.vehicle_id}_branch_${branch.key}`,
            category: branch.category,
            model_label: `Branch ${branch.code}`,
            title: branch.title,
            subtitle: branch.nodes.length ? `${branch.nodes.length} record(s)` : "No records",
            status: String(branch.nodes.length),
            status_tone: branch.nodes.length ? "info" : "secondary",
            children: branch.nodes || [],
            _isBranch: true,
            _branchKey: branch.key,
        }));
    }

    getTreeLevels(tree) {
        const branchNodes = this.getBranchNodes(tree);
        const rootNode = Object.assign({}, tree.vehicle_node, { children: branchNodes });
        const levels = [{ depth: 0, parentLabel: null, parentNode: null, nodes: [rootNode] }];
        if (this.isTreeCollapsed(tree.vehicle_id)) {
            return levels;
        }
        levels.push({ depth: 1, parentLabel: null, parentNode: rootNode, nodes: branchNodes });

        const path = this.state.expandedPath[tree.vehicle_id] || [];
        let currentNodes = branchNodes;
        for (let i = 0; i < path.length; i++) {
            const match = currentNodes.find((n) => n.id === path[i]);
            if (!match || !match.children || !match.children.length) {
                break;
            }
            levels.push({
                depth: i + 2,
                parentLabel: match.title,
                parentNode: match,
                nodes: match.children,
            });
            currentNodes = match.children;
        }
        return levels;
    }

    isNodeExpanded(treeId, depth, nodeId) {
        if (depth === 0) {
            return !this.isTreeCollapsed(treeId);
        }
        const path = this.state.expandedPath[treeId] || [];
        return path[depth - 1] === nodeId;
    }

    toggleLevelNode(treeId, depth, node) {
        if (depth === 0) {
            this.toggleTreeCollapse(treeId);
            return;
        }
        if (!node || !node.children || !node.children.length) {
            return;
        }
        const prev = this.state.expandedPath[treeId] || [];
        if (prev[depth - 1] === node.id) {
            this.state.expandedPath[treeId] = prev.slice(0, depth - 1);
        } else {
            this.state.expandedPath[treeId] = prev.slice(0, depth - 1).concat([node.id]);
        }
    }

    toggleTreeCollapse(vehicleId) {
        this.state.collapsedTrees[vehicleId] = !this.state.collapsedTrees[vehicleId];
    }

    isTreeCollapsed(vehicleId) {
        return Boolean(this.state.collapsedTrees[vehicleId]);
    }

    expandAll() {
        this.state.collapsedTrees = {};
        const nextPath = {};
        for (const tree of this.state.trees) {
            const branchNodes = this.getBranchNodes(tree);
            const firstNonEmpty = branchNodes.find((b) => b.children && b.children.length);
            if (firstNonEmpty) {
                nextPath[tree.vehicle_id] = [firstNonEmpty.id];
            }
        }
        this.state.expandedPath = nextPath;
    }

    collapseAll() {
        this.state.expandedPath = {};
        const nextTrees = {};
        for (const tree of this.state.trees) {
            nextTrees[tree.vehicle_id] = true;
        }
        this.state.collapsedTrees = nextTrees;
    }

    zoomIn() {
        this.state.zoom = Math.min(1.3, +(this.state.zoom + 0.1).toFixed(2));
    }

    zoomOut() {
        this.state.zoom = Math.max(0.6, +(this.state.zoom - 0.1).toFixed(2));
    }

    resetZoom() {
        this.state.zoom = 1;
    }

    get zoomPercent() {
        return `${Math.round(this.state.zoom * 100)}%`;
    }

    get canvasStyle() {
        return `transform: scale(${this.state.zoom}); transform-origin: top left;`;
    }

    get printableVehicleIds() {
        if (this.state.selectedVehicle && this.state.selectedVehicle.id) {
            return [this.state.selectedVehicle.id];
        }
        return (this.state.trees || []).map((tree) => tree.vehicle_id).filter(Boolean);
    }

    async printLifecycleReport() {
        const ids = this.printableVehicleIds;
        if (!ids.length) {
            this.notification.add(_t("Select a vehicle first to print its lifecycle report."), {
                type: "warning",
            });
            return;
        }
        const action = await this.orm.call(
            "automobile.vehicle.hierarchy",
            "action_print_lifecycle_report",
            [ids]
        );
        if (action) {
            await this.action.doAction(action);
        }
    }
}

registry.category("actions").add("automobile_service.vehicle_hierarchy", VehicleHierarchyAction);
