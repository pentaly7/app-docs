package voucher.admin;

import telnetmenu.MenuItem;
import telnetmenu.MenuServer;
import voucher.Codes;
import voucher.Main;

public class AdminMenu implements Codes {
    private final Main app;

    private AdminMenu(Main app) {
        this.app = app;
    }

    public static void open(Main app) {
        AdminMenu menu = new AdminMenu(app);
        MenuServer server = new MenuServer();
        server.add(new MenuItem("RELOAD PARTNERS", "reload", menu));
        server.add(new MenuItem("STOP", "stop", menu));
        server.log(new MenuItem("not an entry", "just text", menu));
    }

    public String reload(int number) throws Exception {
        if (number == RELOAD_PARTNER) {
            return "partners: " + app.getDb().partners().size();
        } else if (number == RELOAD_FEE) {
            return "fees: " + app.getDb().partners().size();
        } else if (number == 31) {
            return "never: " + app.getDb().partners().size();
        }
        return "unknown";
    }

    public String stop(int number) {
        System.exit(0);
        return "";
    }
}
