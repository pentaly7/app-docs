package voucher.data;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.util.concurrent.ConcurrentHashMap;

public class VoucherDb {
    public Connection open() throws Exception {
        return DriverManager.getConnection(System.getenv("DB_URL"));
    }

    public void cancel(String reference) throws Exception {
        StringBuilder query = new StringBuilder("INSERT INTO ");
        query.append("VOUCHER_LOG (REFERENCE, STATUS) ");
        query.append("VALUES (?, 'CANCELLED')");
        PreparedStatement statement = open().prepareStatement(query.toString());
        statement.setString(1, reference);
        statement.executeUpdate();
    }

    public ConcurrentHashMap<String, String> partners() throws Exception {
        ConcurrentHashMap<String, String> out = new ConcurrentHashMap<>();
        ResultSet rows = open().createStatement().executeQuery("SELECT p.CODE, f.FEE " + "FROM PARTNER p " + "JOIN PARTNER_FEE f ON f.CODE = p.CODE");
        while (rows.next()) {
            out.put(rows.getString(1), rows.getString(2));
        }
        return out;
    }
}
