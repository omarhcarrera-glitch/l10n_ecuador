/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component, proxy } from "@odoo/owl";

export class OwlOneDashboard extends Component {
    static template = "owl.OneDashboard";

    setup() {
        this.state = proxy({
            title: "Dashboard",
            information: [],
            countModules: [],
        });
    }
}

registry.category("actions").add("owl.one_dashboard", OwlOneDashboard);
