import * as path from "path";
import * as Mocha from "mocha";
import * as fs from "fs";

export function run(): Promise<void> {
    // Create the mocha test
    const mocha = new Mocha({
        ui: "tdd",
        timeout: 600000, // Building the initial env from conda can be pretty slow.
    });
    mocha.useColors(true);

    const testsRoot = path.resolve(__dirname, "..");

    return new Promise((c, e) => {
        try {
            // Add files to the test suite
            fs.readdirSync(testsRoot, { recursive: true, encoding: "utf8" })
                .filter((f) => f.endsWith(".test.js"))
                .forEach((f) => mocha.addFile(path.resolve(testsRoot, f)));

            // Run the mocha test
            mocha.run((failures) => {
                if (failures > 0) {
                    e(new Error(`${failures} tests failed.`));
                } else {
                    c();
                }
            });
        } catch (err) {
            console.error(err);
            e(err);
        }
    });
}
