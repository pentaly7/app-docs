package voucher.process;

import java.sql.PreparedStatement;
import java.sql.ResultSet;
import voucher.data.VoucherDb;

public class HandlerLoader {
    private final VoucherDb db;

    public HandlerLoader(VoucherDb db) {
        this.db = db;
    }

    /** The class that handles a processing code is a row in MESSAGE_ROUTE. */
    public Handler find(String processingCode) throws Exception {
        PreparedStatement query = db.open().prepareStatement(
                "SELECT HANDLER_CLASS FROM MESSAGE_ROUTE WHERE PROC_CODE = ?");
        query.setString(1, processingCode);
        ResultSet row = query.executeQuery();
        row.next();
        return (Handler) Class.forName(row.getString(1)).getDeclaredConstructor().newInstance();
    }
}
