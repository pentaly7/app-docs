package voucher.data;

import voucher.Main;

public class RetryQueue extends Thread {
    private final Main app;

    public RetryQueue(Main app) {
        this.app = app;
    }

    @Override
    public void run() {
        while (true) {
            resend();
        }
    }

    private void resend() {
        try {
            app.getDb().cancel("retry");
            Thread.sleep(1000);
        } catch (Exception e) {
            interrupt();
        }
    }
}
