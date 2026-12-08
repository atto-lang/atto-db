// Host reference, not an AttoLang compiler guest.
public final class NonStopAdmission {
    public static void main(String[] args) {
        for (int epoch = 1; epoch <= 3; epoch++)
            for (int version = 2; version <= 4; version++)
                for (int value = 6; value <= 8; value++)
                    for (int old = 2; old <= 4; old++) {
                        String status;
                        if (epoch != 2 || version != 3 || value != 7)
                            status = "stale-or-untrusted";
                        else if (old > version) status = "rollback";
                        else if (old == version) status = "duplicate";
                        else status = "installed";
                        System.out.printf("%d,%d,%d,%d,%s%n", epoch, version, value, old, status);
                    }
    }
}
