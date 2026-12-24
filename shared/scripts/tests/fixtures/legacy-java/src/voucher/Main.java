package voucher;

import voucher.admin.AdminMenu;
import voucher.data.RetryQueue;
import voucher.data.VoucherDb;
import voucher.net.Gateway;

public class Main {
    private final VoucherDb db = new VoucherDb();

    public static void main(String[] args) {
        new Main().start(Integer.parseInt(args[0]));
    }

    private void start(int port) {
        new RetryQueue(this).start();
        new Gateway(this, port).listen();
        AdminMenu.open(this);
    }

    public VoucherDb getDb() {
        return db;
    }
}
