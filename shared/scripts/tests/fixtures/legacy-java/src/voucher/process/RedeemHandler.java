package voucher.process;

import org.jpos.iso.ISOMsg;

public class RedeemHandler implements Handler {
    @Override
    public String handle(ISOMsg message) throws Exception {
        String code = message.getString(48);
        return code.isEmpty() ? "30" : "00";
    }
}
