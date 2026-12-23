import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { registry } from "@web/core/registry";
import { BaseOptionComponent } from "@html_builder/core/utils";
import { END } from "@html_builder/utils/option_sequence";

/** Style: Light (default) or Dark, a class on the section. */
export class KitTeaserOption extends BaseOptionComponent {
    static template = "rvs_website_kit_teaser.KitTeaserOption";
    static selector = ".s_kit_teaser";
}

class KitTeaserOptionPlugin extends Plugin {
    static id = "rvsKitTeaserOption";
    resources = {
        builder_options: [withSequence(END, KitTeaserOption)],
    };
}

registry.category("website-plugins").add(KitTeaserOptionPlugin.id, KitTeaserOptionPlugin);
