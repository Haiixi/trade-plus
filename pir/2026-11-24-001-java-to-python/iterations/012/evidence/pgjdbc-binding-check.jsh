import java.util.*;
import java.time.*;
import java.sql.Timestamp;
import org.postgresql.jdbc.TimestampUtils;
TimestampUtils tu = new TimestampUtils(false, () -> TimeZone.getTimeZone("UTC"));
Calendar utc = Calendar.getInstance(TimeZone.getTimeZone("UTC"));
Instant i1 = Instant.parse("2025-06-04T00:14:55.123456789Z");
Instant i2 = Instant.parse("2025-06-04T00:14:55.999999900Z");
System.out.println("pgjdbc-42.7.11 setTimestamp binding of now=00:14:55.123456789Z -> " + tu.toString(utc, Timestamp.from(i1)));
System.out.println("pgjdbc-42.7.11 setTimestamp binding of now=00:14:55.999999900Z -> " + tu.toString(utc, Timestamp.from(i2)));
/exit
