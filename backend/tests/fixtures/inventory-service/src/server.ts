import { app } from "./app";

const PORT = Number(process.env.PORT || 8003);

if (require.main === module) {
  app.listen(PORT, () => {
    // eslint-disable-next-line no-console
    console.log(`Inventory Service listening on port ${PORT}`);
  });
}
